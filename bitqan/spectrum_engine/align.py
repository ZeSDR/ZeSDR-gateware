#
# align.py: Align, each frame onto the FFT's grid of M positions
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
# The alignment of the spectrum engine (REQ-SPE-001): the FFT takes frames back
# to back on a grid of its own, positions 0 to M - 1 without a gap, and the
# stepper starts a frame wherever a dwell's delay ends. Every sample of a frame
# is written into a buffer of M samples, and the frame is read back from the
# grid's next slot on: a Replay slot. A frame whose first word comes with
# `grid` 0 is taken as it comes, a Live slot, since it would be read and
# written at one address in one clock; a slot without a frame is Empty and
# carries zeros. A slot is real when it carried all M samples of one frame; one
# word of `slots` says so when it ends, with the frame's facts.
#
# Every register but the two `valid` moves only in a clock with `run`, so
# the positions run on across a pause; `grid` and `fill` have no reset,
# so that the positions run on across a reset of the domain too, which
# the stage rule relies on. `grid` is the one counter of positions; the
# buffer's write address `fill` counts the frames' samples alone.

from migen import Cat, If, Memory, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.time_base import TIME_BITS
from bitqan.dsp import pipeline
from bitqan.rfic.layouts import RFIC_BAND_BITS
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS
from bitqan.spectrum_engine import layouts

# The kinds of a slot.
ALIGN_EMPTY = 0
ALIGN_LIVE = 1
ALIGN_REPLAY = 2
ALIGN_KIND_BITS = 2

# The ranks from a position decided to its element: the read, the output
# register, the element.
ALIGN_LATENCY = 3


class Align(LiteXModule):
    """The frames onto the FFT's grid.

    Streams:  `sink`, spectrum_engine.samples: the frames' samples, never
              waits; `source`, dsp.element(n, 12): one element a
              position, the sample or zeros, `pos` the position, offered
              in the clock after each clock with `run`, ALIGN_LATENCY
              positions after it was decided; `slots`,
              spectrum_engine.slot: one word in the clock after a slot's
              last position, `real` and the frame's facts. Neither source
              waits.
    Signals:  `run` (in): a position is decided in this clock.
    Registers: none of the bus.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two.
    """

    def __init__(self, n):
        """Builds the alignment; the argument is the class's."""
        size = 2**n
        self.sink = sink = stream.Endpoint(layouts.samples)
        self.source = source = stream.Endpoint(pipeline.element(n, RFIC_SAMPLE_BITS))
        self.slots = slots = stream.Endpoint(layouts.slot)
        self.run = run = Signal()
        self.comb += sink.ready.eq(1)

        # The registers: the place on the grid and the buffer's places,
        # without a reset; the control registers, with one.
        self.grid = grid = Signal(n, reset_less=True)
        # `at_zero`: `grid` is 0, a register beside it, set with `grid`'s step
        # from M - 1 and so without a reset either, so that a slot's first
        # clock is no compare of `grid` (ARCH-062).
        at_zero = Signal(reset=1, reset_less=True)
        fill = Signal(n, reset_less=True)
        first = Signal(n, reset_less=True)
        base = Signal(n, reset_less=True)
        time = Signal(TIME_BITS, reset_less=True)
        band = Signal(RFIC_BAND_BITS, reset_less=True)
        pending = Signal()
        inside = Signal()
        kind = Signal(ALIGN_KIND_BITS)
        mine = Signal()
        broken = Signal()

        # What this clock's word is: one, a frame's first, its last, a
        # cut; and whether a slot begins or ends.
        word = Signal()
        starts = Signal()
        ends = Signal()
        cut = Signal()
        opening = Signal()
        closing = Signal()
        self.comb += [
            word.eq(run & sink.valid),
            starts.eq(word & ~inside),
            ends.eq(word & sink.last & ~sink.error),
            cut.eq(word & sink.error),
            opening.eq(run & at_zero),
            closing.eq(run & (grid == size - 1)),
        ]

        # The kind of the position decided now: decided in a slot's first
        # clock, held to its last.
        kind_now = Signal(ALIGN_KIND_BITS)
        self.comb += If(opening,
            If(starts, kind_now.eq(ALIGN_LIVE)).Elif(
                pending & ~cut, kind_now.eq(ALIGN_REPLAY)).Else(kind_now.eq(ALIGN_EMPTY)),
        ).Else(kind_now.eq(kind))

        # 1. The buffer is written by the frames' words alone.
        self.buffer = Memory(2 * RFIC_SAMPLE_BITS, size)
        self.specials += self.buffer
        write = self.buffer.get_port(write_capable=True, read_capable=False)
        self.specials += write
        self.comb += [write.adr.eq(fill), write.we.eq(word & ~sink.error),
                      write.dat_w.eq(Cat(sink.i, sink.q))]
        self.sync += If(word & ~sink.error, fill.eq(fill + 1))

        # 2. to 5. The frame's words: its first, its slot's kind, a
        # pending frame, the cuts; the slot's facts with its first clock.
        self.sync += If(run,
            If(word, inside.eq(~sink.last)),
            grid.eq(grid + 1),
            at_zero.eq(grid == size - 1),
            If(opening,
                kind.eq(kind_now), pending.eq(0), broken.eq(0), base.eq(first),
                If(kind_now != ALIGN_EMPTY,
                    time.eq(sink.time), band.eq(sink.band), mine.eq(~sink.last),
                ).Else(mine.eq(0)),
            ).Elif(starts,
                pending.eq(1), first.eq(fill),
            ),
            If(cut,
                If(mine, broken.eq(1), mine.eq(0)).Else(pending.eq(0)),
            ).Elif(ends & ~opening, mine.eq(0)),
        )

        # 6. The read of a Replay slot: at `first` in its first clock,
        # then at `base` + `grid`; its output register moves with `run`.
        kept = pipeline.registered_read(self, self.buffer, Mux(at_zero, first, base + grid),
                                        run & (kind_now == ALIGN_REPLAY), run)

        # 7. The element, three positions after its position: the buffer's
        # word, the word as it came through two registers, or zeros.
        live = pipeline.delayed(self, Cat(sink.i, sink.q), 2, run)
        kind_late = pipeline.delayed(self, kind_now, 2, run)
        sample = Signal(2 * RFIC_SAMPLE_BITS)
        self.comb += If(kind_late == ALIGN_REPLAY, sample.eq(kept)).Elif(
            kind_late == ALIGN_LIVE, sample.eq(live))
        self.sync += [
            source.valid.eq(run),
            If(run,
                Cat(source.re, source.im).eq(sample),
                source.pos.eq(pipeline.delayed(self, grid, ALIGN_LATENCY - 1, run)),
            ),
        ]

        # 8. A slot ends: real if it carried a frame not cut, a cut in this
        # clock included.
        self.sync += [
            slots.valid.eq(closing),
            If(closing,
                slots.real.eq((kind_now != ALIGN_EMPTY) & ~broken & ~(cut & mine)),
                slots.time.eq(time), slots.band.eq(band),
            ),
        ]
