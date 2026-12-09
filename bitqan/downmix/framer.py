#
# framer.py: Framer, the downmixers' samples as packets of whole frames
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
# The downmixers' Framer (REQ-DMX-002): it writes the four downmixers' samples
# in frame order, as packets of whole frames, each with its facts. A frame is
# the 32 instants from a multiple of 32: in each instant that is a multiple of
# a downmixer's decimation that downmixer's sample, the lowest downmixer first.
# A packet is `frames` whole frames from its `counter` on.
#
# The samples of one instant arrive from all downmixers in one clock. The
# lowest is chosen in that clock, straight from its sink; the others are
# marked waiting and chosen one a clock after, read in their downmixers'
# output registers, which hold (downmix.sample). The framer keeps no copy
# of a sample. It cannot wait: it hands its words to the library's
# FrameCut, whose one rule decides what cannot be sent (ARCH-008). A sample
# that FrameCut cannot take cuts its packet, which then ends with one word
# of `last` and `error`; a frame whose first sample it cannot take begins
# no packet, and FrameCut's word of `begin`, `last` and `error` stands for
# it; the sender forgets both and counts them in dmx_dropped (LOSS-001).
# The library's FrameGate and Packetizer do not fit here: the samples
# cannot wait for a header, which the sender makes in sys.

from functools import reduce
from operator import or_

from migen import Cat, If, Mux, Signal
from migen.genlib.record import Record
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_cut import FrameCut
from bitqan.downmix import layouts, packets


class Framer(LiteXModule):
    """The downmixers' samples in frame order, as packets.

    Streams:  `sinks[0]` to `sinks[3]`, layout downmix.sample, never wait, their
              payload holds: the downmixers' samples. `source`, layout
              downmix.packet, of the "starting" kind: the packets, from
              FrameCut's register.
    Signals:  `frames`, `samples`, `settings` (in): of the settings in
              force, registers of the latch. `framing` (in): a record of
              layout downmix.framing from Start: `go`, `run`, `time`.
              `idle` (out): no packet is under way and FrameCut owes
              nothing; from two registers.
    Registers: none.
    Clock domains: one, `sys` (renamed by the block to the port's clock).
    """

    def __init__(self):
        """Builds the order, the packet's state and its FrameCut."""
        self.sinks = [stream.Endpoint(layouts.sample) for _ in range(packets.DOWNMIXERS)]
        self.frame_cut = FrameCut(layouts.packet)
        self.source = self.frame_cut.source
        self.frames = Signal(layouts.DMX_COUNT_BITS)
        self.samples = Signal(layouts.DMX_COUNT_BITS)
        self.settings = Signal(layouts.DMX_SETTINGS_BITS)
        self.framing = Record(layouts.framing)
        self.idle = Signal(reset=1)

        chosen, first_of_frame, data = self._order()
        self._packet(chosen, first_of_frame, data)

    def _order(self):
        """The order: in each clock the lowest of the samples arriving and
        those waiting is chosen, the others wait. Returns `chosen` (a
        sample is chosen in this clock), whether samples arrive in this
        clock that begin a frame, and the chosen sample's word: Q above
        I."""
        count = packets.DOWNMIXERS
        arriving = Signal(count)
        waiting = Signal(count)
        candidates = Signal(count)
        pick = Signal(count)
        self.comb += [
            arriving.eq(Cat(*[sink.valid for sink in self.sinks])),
            candidates.eq(arriving | waiting),
        ]

        # The lowest candidate: the lowest downmixer first (REQ-DMX-002).
        lowest = candidates[0]
        self.comb += pick[0].eq(candidates[0])
        for n in range(1, count):
            self.comb += pick[n].eq(candidates[n] & ~lowest)
            lowest = lowest | candidates[n]
        # Whether any sample waits, a register beside `waiting`, so that
        # whether one is chosen asks four arrivals and one register, not
        # all eight candidates (ARCH-062).
        waits = Signal()
        self.sync += [
            waiting.eq(candidates & ~pick),
            waits.eq((candidates & ~pick) != 0),
        ]

        # The chosen sample, read in its downmixer's output registers.
        chosen = Signal()
        frame = Signal()
        data = Signal(len(self.frame_cut.sink.data))
        self.comb += chosen.eq((arriving != 0) | waits)
        cases = (data.eq(0),)
        for n in reversed(range(count)):
            sink = self.sinks[n]
            cases = If(pick[n], data.eq(Cat(sink.i, sink.q))).Else(*cases),
        self.comb += cases

        # Whether the instant's samples begin a frame, read where the start
        # reads it, at an arrival: the samples of one instant agree, and no
        # sample waits then, as an instant's four leave before the next comes.
        # So the arriving samples' marks give it, with no choice of the sample
        # behind them (ARCH-062). A mark implies an arrival.
        self.comb += frame.eq(reduce(or_, [sink.valid & sink.frame for sink in self.sinks]))
        return chosen, frame, data

    def _packet(self, chosen, first_of_frame, data):
        """The packet's state and its words, handed to FrameCut."""
        fc = self.frame_cut
        offer = fc.sink
        framing = self.framing

        # The state: a packet under way, the samples it still takes, and
        # whether that is its last, a register kept beside `left` so that the
        # start's decision meets no comparison of the count behind it
        # (ARCH-062). The word that ends the packet is its start's, of one
        # sample, or a later word's at its last: each beside the other, not
        # chosen behind the start (ARCH-062).
        active = Signal()
        left = Signal(layouts.DMX_COUNT_BITS, reset_less=True)
        left_last = Signal(reset_less=True)
        start = Signal()
        writes = Signal()
        ends = Signal()
        self.comb += [
            # A frame starts a packet with an instant's first sample that
            # begins it, while go is high and no packet is under way.
            start.eq(~active & first_of_frame & framing.go),
            writes.eq(start | (active & chosen)),
            ends.eq((start & (self.samples == 1)) | (active & chosen & left_last)),
            # Receive gone off gives the packet up: FrameCut cuts it.
            fc.stop.eq(active & ~framing.run),
            self.idle.eq(~active & fc.idle),
        ]

        # The state moves with the words handed over; a packet that
        # FrameCut cut, gave up or refused at its start is under way no
        # more.
        self.sync += [
            If(writes,
                active.eq(~ends),
                left.eq(Mux(start, self.samples - 1, left - 1)),
                left_last.eq(Mux(start, self.samples == 2, left == 2)),
            ),
            If(fc.stop | fc.cut | fc.refused, active.eq(0)),
        ]

        # The facts, taken at the packet's start and held to its last word
        # (IF-003); the first word takes them as they stand.
        frames = Signal(len(offer.frames), reset_less=True)
        settings = Signal(len(offer.settings), reset_less=True)
        counter = Signal(len(offer.counter), reset_less=True)
        self.sync += If(start,
            frames.eq(self.frames),
            settings.eq(self.settings),
            counter.eq(framing.time),
        )

        # The word: the chosen sample, `begin` on a packet's first,
        # `last` on the one that brings the count to 0.
        self.comb += [
            offer.valid.eq(writes),
            offer.data.eq(data),
            offer.begin.eq(start),
            offer.last.eq(ends),
            offer.error.eq(0),
            offer.frames.eq(Mux(start, self.frames, frames)),
            offer.settings.eq(Mux(start, self.settings, settings)),
            offer.counter.eq(Mux(start, framing.time, counter)),
        ]
