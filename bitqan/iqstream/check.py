#
# check.py: the IQ stream's check, slot 1's payloads to the ring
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
# The IQ stream's check: every payload slot 1 delivers is checked, and the
# sound sample packets pass on as words for the ring, without the slot ever
# being held (ARCH-008). A payload's verdict is taken from its first two words
# into registers (REG-001) and meets its second word at the FrameGate; its
# first word goes no further. The skid, a Queue of 512 words behind a stage of
# one word, is not asked for room: the library's FrameCut stands in front of
# the stage, so that a word that finds both full cuts its packet, a closing
# word following the words already in them, and a packet whose first word
# finds them full does not start, its refused start one word of `begin`,
# `last` and `error`; each counts once in `overflow` (REQ-IQ-006, LOSS-001).
#
# The header's fields are read at the places the format `iq` gives them:
# a field's word is its byte offset divided by 4, its bits start at 8
# times the rest; with little-endian numbers each is a slice of its word.

from migen import If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream
from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.frame_cut import FrameCut
from bitqan.common.frame_gate import FrameGate
from bitqan.common.queue import Queue
from bitqan.iqstream.format import IQ
from bitqan.iqstream.layouts import (IQ_PACKET_BYTES_BITS, announce, header_field,
                                     packet_bytes_expr, ring_word)
from bitqan.iqstream.packets import IQ_HEADER_SIZE, IQ_TYPE_SAMPLES, word_field
from bitqan.rfic.layouts import RFIC_CHANNELS
from bitqan.slots.layouts import slot_rx

# The skid's words.
CHECK_SKID_DEPTH = 512

# The words of the delay, so that the verdict is in a register when a
# payload's second word reaches the gate.
CHECK_DELAY = 2

# The payload's words by number: its first, its second, any later one.
CHECK_WORD_0, CHECK_WORD_1, CHECK_REST = 0, 1, 2

# A word at FrameCut: the ring's word, and `begin` on a packet's first.
CHECK_CUT_WORD = EndpointDescription(ring_word.payload_layout + [("begin", 1)])


class Check(LiteXModule):
    """Checks each payload of slot 1 and passes the sound sample packets
    on as words for the ring.

    Streams:  `sink` (slot_rx, in): whole payloads, at least 11 clocks
              apart; `ready` is the constant 1.
              `source` (ring_word, out): to the ring, a packet from its
              second word, `last` with its last; a cut packet ends with a
              word of `last` and `error`. The skid's registered output; it
              may wait.
              `announce` (announce, out): a sound payload's `free_kb`, one
              clock, from a register.
    Signals:  `tx` (in, 2): mode.tx. `run` (in): from the flush.
              `unknown`, `disabled`, `overflow` (out): one clock each, from
              registers: a payload that was not sound; a sample packet while
              transmit does not run; a sample packet cut for want of room,
              or one that could not start.
              `idle` (out): a register: no payload on its way through the
              check, nothing owed, the stage and the skid empty.
    Registers: none of software's.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the check; it has no parameter."""
        self.sink = stream.Endpoint(slot_rx)
        self.source = stream.Endpoint(ring_word)
        self.announce = stream.Endpoint(announce)
        self.tx = Signal(RFIC_CHANNELS)
        self.run = Signal()
        self.unknown = Signal()
        self.disabled = Signal()
        self.overflow = Signal()
        self.idle = Signal(reset=1)

        # ARCH-008: the sink never waits; the inlet is a forward stage
        # whose source is always taken.
        self.inlet = inlet = stream.Buffer(slot_rx)
        self.comb += [
            self.sink.connect(inlet.sink, omit={"ready"}),
            self.sink.ready.eq(1),
            inlet.source.ready.eq(1),
        ]
        word = inlet.source

        # The payload's word by number, and the clocks of its verdict.
        index = Signal(2)
        self.sync += If(word.valid,
            If(word.last, index.eq(CHECK_WORD_0)).Elif(index != CHECK_REST, index.eq(index + 1)),
        )
        self._verdict(word, index)
        self._words(word, index)

    def _verdict(self, word, index):
        """Steps 1 to 3: the fields of words 0 and 1 into registers, the
        verdict in the clock after word 1, into registers."""
        kind = Signal(word_field(IQ, "type")[2], reset_less=True)
        free = Signal(len(self.announce.free_kb), reset_less=True)
        tx = Signal(RFIC_CHANNELS, reset_less=True)
        run = Signal(reset_less=True)
        length = Signal(len(word.length), reset_less=True)
        need = Signal(IQ_PACKET_BYTES_BITS, reset_less=True)
        header = Signal(reset_less=True)
        counted = Signal(reset_less=True)
        first = word.valid & (index == CHECK_WORD_0)
        second = word.valid & (index == CHECK_WORD_1)

        # Word 0: the type and free_kb; the mode and `run` once a payload.
        # Word 1: the length the packet must have, and the verdict but for
        # the length (below).
        def field(name):
            """The field `name` of the format `iq` in this clock's word."""
            return header_field(word.data, IQ, name)

        # Sound: type 1, and the header alone, or sets of one or both channels
        # inside `tx` at the length they ask. What word 1 decides is taken with
        # it into `header` and `counted`, so that the verdict's clock compares
        # the length alone (ARCH-062).
        sets, channels = field("sets"), field("channels")
        mask = channels[:RFIC_CHANNELS]
        typed = kind == IQ_TYPE_SAMPLES
        known = (channels != 0) & (channels[RFIC_CHANNELS:] == 0)
        allowed = (tx == 0) | ((mask & ~tx) == 0)
        self.sync += [
            If(first,
                kind.eq(field("type")), free.eq(field("free_kb")),
                tx.eq(self.tx), run.eq(self.run), length.eq(word.length),
            ),
            If(second,
                need.eq(packet_bytes_expr(sets, mask)),
                header.eq(typed & (sets == 0) & (length == IQ_HEADER_SIZE)),
                counted.eq(typed & (sets != 0) & known & allowed),
            ),
        ]

        # The verdict's clock: after word 1, or after a payload of one word,
        # which is not sound.
        judge = Signal()
        short = Signal()
        self.sync += [
            judge.eq(second),
            short.eq(first & word.last),
        ]

        samples = Signal()
        self.comb += samples.eq(counted & (length == need))

        # The verdict into registers: the gate's `allow`, the events, the
        # announcement of a sound payload's free_kb.
        self.passing = Signal()
        self.sync += [
            If(judge, self.passing.eq(samples & run)),
            self.unknown.eq(short | judge & ~header & ~samples),
            self.disabled.eq(judge & samples & ~run),
            self.announce.valid.eq(judge & (header | samples)),
            self.announce.free_kb.eq(free),
        ]
        self.judged = judge | short
        self.judged_passing = judge & samples & run

    def _words(self, word, index):
        """Step 4 and the skid: words 1 to the last through the delay and
        the gate; a word that finds the skid full cuts its packet."""
        # Word 0 goes no further; the others into the delay, whose source
        # is always taken.
        self.delay = delay = stream.Delay(ring_word, CHECK_DELAY)
        self.gate = gate = FrameGate(ring_word)
        self.comb += [
            delay.sink.valid.eq(word.valid & (index != CHECK_WORD_0)),
            delay.sink.data.eq(word.data),
            delay.sink.last.eq(word.last),
            delay.source.connect(gate.sink),
            gate.allow.eq(self.passing),
        ]

        # The skid, block RAM (RES-001), not asked for room.
        self.skid = skid = Queue(ring_word, CHECK_SKID_DEPTH, "block")
        self.comb += skid.source.connect(self.source)

        # FrameCut in front of the skid: a packet's words with `begin` on
        # its first; what it cannot send, it cuts or refuses, and each
        # counts once in `overflow`. Between them a stage whose `ready` is
        # a register, so that the skid's level reaches none of FrameCut's
        # decisions (ARCH-062).
        w = gate.source
        self.frame_cut = fc = FrameCut(CHECK_CUT_WORD)
        self.skid_stage = stage = stream.PipeReady(ring_word)
        inside = Signal()
        self.comb += [
            w.connect(fc.sink, omit={"ready"}),
            fc.sink.begin.eq(~inside),
            w.ready.eq(1),
            fc.source.connect(stage.sink, omit={"begin"}),
            stage.source.connect(skid.sink),
        ]
        self.sync += [
            If(w.valid, inside.eq(~w.last)),
            self.overflow.eq(fc.cut | fc.refused),
        ]

        # `idle`: no payload from its word 0 to its verdict, or, passing, to
        # its last word at the gate; nothing owed; the stage and the skid
        # empty.
        busy = Signal()
        self.sync += [
            If(word.valid & (index == CHECK_WORD_0) & ~word.last,
                busy.eq(1),
            ).Elif(self.judged & ~self.judged_passing | w.valid & w.last,
                busy.eq(0),
            ),
            self.idle.eq(~busy & fc.idle & ~stage.source.valid & (skid.level == 0) &
                         ~skid.source.valid),
        ]
