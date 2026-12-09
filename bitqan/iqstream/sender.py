#
# sender.py: the IQ stream's sender, packets into the slot's payloads
#
# Copyright (c) 2026 Milosch Meriac <meriac@bitqan.ae>
#    developed at Bitqan Systems Design (bitqan.ae)
#         From Idea to Manufacturable Product
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0
#
#
# The IQ stream's sender: the packets that crossed from the port's clock made
# into the slot's payloads. Each packet is decided once, with its first word
# (the host has room, the slot is set), its samples packed by Pack, the header
# of the format `iq` put in front and the payload stored whole by the library's
# PayloadSender; and the header-only packet made when Beat finds it due
# (REQ-IQ-001, -002, -006). Pack and Beat are modules of their own, each with
# one job (MOD-001).
#
# The words' way, each stage a library component or a module of the
# sender: FrameMend (a full stage, the sink's `ready` a register),
# FrameGate (whole packets or none), Pack (its two register stages),
# packet.Arbiter between the packed words and the header-only beat, the
# PayloadSender: its Packetizer, whose words go straight into its
# PayloadQueue's own register stage (COMP-001, ARCH-018). The header's
# facts are a register of their own, `header`, which only changes once the
# header it holds has left: a packet's first sample enters Pack only while
# `header_busy` is low. `free_kb` is taken into a register of its own, so
# that no path enters the sender and leaves it (IF-002).

from migen import If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import packet, stream

from bitqan.common.frame_gate import FrameGate
from bitqan.common.frame_mend import FrameMend
from bitqan.common.payload_queue import PAYLOAD_SINK, PAYLOAD_SOURCE
from bitqan.common.payload_sender import PayloadSender
from bitqan.common.time_base import TIME_BITS
from bitqan.iqstream.beat import BEAT_IDLE_BITS, Beat
from bitqan.iqstream.format import IQ
from bitqan.iqstream.layouts import (IQ_FREE_KB_BITS, IQ_PACKET_BYTES_BITS, IQ_SETS_BITS,
                                     announce, rx_sample, sample_bytes_expr)
from bitqan.iqstream.pack import Pack
from bitqan.iqstream.packets import IQ_FREE_KB_MORE, IQ_FREE_UNIT, IQ_HEADER_SIZE, IQ_TYPE_SAMPLES
from bitqan.rfic.layouts import RFIC_CHANNELS

# The host's space in bytes: 0xFFFE units of 1 024 at most.
SENDER_SPACE_BITS = 26

# The payload queue: its words and its payloads.
IQ_QUEUE_DEPTH = 8192
IQ_QUEUE_FRAMES = 256


class Sender(LiteXModule):
    """Makes slot 1's payloads of the packets that crossed, and the
    header-only packet.

    Streams:  `sink` (rx_sample, in): from crossing 28; its `ready` is
              FrameMend's register.
              `source` (PAYLOAD_SOURCE, out): slot 1's payloads, whole,
              with `length` and `sum`; the payload queue's, registered.
              `announce` (announce, in): the host's space, one clock.
    Signals:  `samples` (out): a register, taken with each word the
              PayloadSender takes, so that it stands with that word in the
              queue's register stage: it belongs to a sample packet, not a
              header-only one.
              `kept`, `dropped` (out): the payload queue's pulses,
              registers, one clock each: a payload kept whole, one
              forgotten.
              `set` (in): status.set of slot 1.
              `alive`, `time` (in): of the record `mode`.
              `free_kb` (in): the ring's `space`.
              `idle_ms` (in): `iq_idle_ms`, a register's output.
              `held`, `refused` (out): one clock each, from registers: a
              packet not sent for want of the host's space; for a slot that
              is not set.
    Registers: none of software's.
    Clock domains: one, `sys`.

    sys_clk_freq: sys's frequency in Hz, for the millisecond.
    """

    def __init__(self, sys_clk_freq):
        """Builds the sender; the parameter is the class's."""
        self.sink = stream.Endpoint(rx_sample)
        self.source = stream.Endpoint(PAYLOAD_SOURCE)
        self.announce = stream.Endpoint(announce)
        self.samples = Signal()
        self.set = Signal()
        self.alive = Signal()
        self.time = Signal(TIME_BITS)
        self.free_kb = Signal(IQ_FREE_KB_BITS)
        self.idle_ms = Signal(BEAT_IDLE_BITS)
        self.held = Signal()
        self.refused = Signal()

        # The inlet: the mend at the sink, the gate behind it.
        self.mend = FrameMend(rx_sample, may_hold=True)
        self.gate = FrameGate(rx_sample)
        self.comb += [
            self.sink.connect(self.mend.sink),
            self.mend.alive.eq(self.alive),
            self.mend.source.connect(self.gate.sink),
        ]
        self._verdict()
        self._pack()
        self._header(sys_clk_freq)

    def _verdict(self):
        """The verdict of a packet in the clock its first word is taken at
        the sink, into registers (REG-001), and the host's space."""
        sink = self.sink
        allow = Signal()
        limited = Signal()

        # The host's space less a packet's header, so that the packet's
        # 16 bytes of header are no addition in the verdict's path
        # (ARCH-062): negative while the space holds no header. A packet
        # fits if its bytes of samples, 3 x sets x n, are no more than
        # it. The cutter begins no packet without a channel (ARCH-073).
        room = Signal((SENDER_SPACE_BITS + 1, True), reset_less=True)
        samples = Signal(IQ_PACKET_BYTES_BITS)
        self.comb += samples.eq(sample_bytes_expr(sink.sets, sink.channels))

        # The first of held, refused and pass.
        begins = Signal()
        holds = Signal()
        self.comb += [
            begins.eq(sink.valid & sink.ready & sink.begin),
            holds.eq(self.set & limited & (samples > room)),
            self.gate.allow.eq(allow),
        ]
        self.sync += [
            self.held.eq(begins & holds),
            self.refused.eq(begins & ~self.set),
            If(begins, allow.eq(self.set & ~holds)),
        ]

        # The host's space, kept only while the slot is set: an
        # announcement replaces it and wins over a pass in its clock.
        self.sync += If(~self.set,
            limited.eq(0),
            room.eq(-IQ_HEADER_SIZE),
        ).Elif(self.announce.valid,
            room.eq(self.announce.free_kb * IQ_FREE_UNIT - IQ_HEADER_SIZE),
            limited.eq(self.announce.free_kb != IQ_FREE_KB_MORE),
        ).Elif(begins & ~holds & limited,
            room.eq(room - samples - IQ_HEADER_SIZE),
        )

    def _pack(self):
        """Pack behind the gate. A packet's first sample enters it only
        while `header_busy` is low; with it, `header` takes the packet's
        facts (`enters_first`)."""
        inlet = self.gate.source
        self.pack = pack = Pack()
        self.header_busy = Signal()
        self.enters_first = Signal()
        waits = inlet.begin & self.header_busy
        self.comb += [
            pack.sink.valid.eq(inlet.valid & ~waits),
            pack.sink.data.eq(inlet.data),
            pack.sink.begin.eq(inlet.begin),
            pack.sink.error.eq(inlet.error),
            pack.sink.last.eq(inlet.last),
            inlet.ready.eq(pack.sink.ready & ~waits),
            self.enters_first.eq(inlet.valid & inlet.ready & inlet.begin),
        ]

    def _header(self, sys_clk_freq):
        """The header's register, the header-only beat with Beat, the
        arbiter, the PayloadSender at the source, `free_kb` through a
        register."""
        inlet = self.gate.source

        # The packed words and the beat, one whole payload at a time.
        beat = stream.Endpoint(PAYLOAD_SINK)
        joined = stream.Endpoint(PAYLOAD_SINK)
        self.arbiter = packet.Arbiter([self.pack.source, beat], joined)

        # The PayloadSender of the format `iq`, its facts from `header` and
        # from `free_kb`'s register; its Packetizer's words go into the
        # queue's register stage, which never waits (IF-002), and the
        # queue's payloads leave as the source.
        self.payload = payload = PayloadSender(IQ, IQ_QUEUE_DEPTH, IQ_QUEUE_FRAMES)
        pk = payload.sink
        self.first_taken = first_taken = packet.Status(pk)
        sets = Signal(IQ_SETS_BITS, reset_less=True)
        channels = Signal(RFIC_CHANNELS, reset_less=True)
        time = Signal(TIME_BITS, reset_less=True)
        free_kb = Signal(IQ_FREE_KB_BITS, reset_less=True)
        self.sync += free_kb.eq(self.free_kb)
        self.comb += [
            joined.connect(pk),
            pk.type.eq(IQ_TYPE_SAMPLES),
            pk.free_kb.eq(free_kb),
            pk.sets.eq(sets),
            pk.channels.eq(channels),
            pk.counter.eq(time),
            payload.source.connect(self.source),
        ]
        self.kept = payload.kept
        self.dropped = payload.dropped

        # `samples`, with every word the PayloadSender takes, so that it
        # stands with that word in the queue's register stage: the
        # Packetizer passes a payload's words in the clock it takes them,
        # and the arbiter's grant is with the packed words.
        self.sync += If(pk.valid & pk.ready, self.samples.eq(self.arbiter.grant == 0))

        # Beat: the header-only packet due, from `begun`, a register that
        # pulses once a payload began.
        self.beat = timing = Beat(sys_clk_freq)
        begun = Signal()
        self.comb += [
            timing.set.eq(self.set),
            timing.idle_ms.eq(self.idle_ms),
            timing.begun.eq(begun),
        ]

        # `header` takes a packet's facts with its first sample, or the
        # beat's when it is due and nothing else begins; it is busy until
        # the Packetizer takes the payload's first word: its header has
        # left.
        offered = Signal()
        begins = Signal()
        self.comb += [
            begins.eq(timing.due & ~offered & ~self.header_busy & ~self.enters_first),
            beat.valid.eq(offered),
            beat.last.eq(1),
        ]
        self.sync += [
            begun.eq(self.enters_first | begins),
            If(self.enters_first,
                sets.eq(inlet.sets), channels.eq(inlet.channels), time.eq(inlet.time),
                self.header_busy.eq(1),
            ).Elif(begins,
                sets.eq(0), channels.eq(0), time.eq(self.time),
                self.header_busy.eq(1),
                offered.eq(1),
            ).Elif(pk.valid & pk.ready & first_taken.first,
                self.header_busy.eq(0),
            ),
            If(beat.valid & beat.ready, offered.eq(0)),
        ]
