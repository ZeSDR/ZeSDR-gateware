#
# butterfly.py: Butterfly, one stage of the FFT: sum and difference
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
# One butterfly of the FFT's single-path delay feedback pipeline (REQ-SPE-001),
# in the arithmetic of fixed.py: of the two elements of a frame that lie D
# positions apart, the sum at the first and the difference at the second. A
# delay line keeps D elements: in the first D positions of each block of 2 D it
# takes the input and passes on what it held, the differences of the block
# before; in the second D it passes on the sum of what it held and the input,
# and takes their difference. An element leaves labelled D positions
# earlier.
#
# The line is a register for D = 1, LUT RAM read without a clock up to
# BUTTERFLY_LUTRAM_DEPTH, and block RAM above, read with the clock two
# elements ahead through its output register (RES-001).

from migen import Cat, If, Memory, Mux, Signal, log2_int
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import pipeline

# The longest delay line in LUT RAM.
BUTTERFLY_LUTRAM_DEPTH = 32

# A butterfly's ranks: its source.
BUTTERFLY_LATENCY = 1


class Butterfly(LiteXModule):
    """One butterfly with a delay line of `delay` elements.

    Streams:  `sink`, dsp.element(n, bits_in): the elements in the order
              the stage before leaves them; `source`, dsp.element(n,
              bits_out): the sums and differences, `pos` the input's less
              `delay`, modulo 2^n, BUTTERFLY_LATENCY element later.
              Neither waits.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n:        the FFT's size as a power of two.
    delay:    D, a power of two from 2^(n - 1) down to 1.
    turns:    the second butterfly of a radix-2^2 pair: its input is
              turned by -j where both its bit log2(D) and its bit
              log2(2 D) of `pos` are high.
    bits_in, bits_out: the widths of `re` and `im` in and out.
    halve:    each result halved, rounded half up: the butterflies past
              fixed.MAX_BITS.
    """

    def __init__(self, n, delay, turns, bits_in, bits_out, halve):
        """Builds the butterfly; the arguments are the class's. Raises
        ValueError for a delay that is no power of two up to 2^(n - 1),
        or up to 2^(n - 2) with `turns`."""
        # Refuse a delay the frame does not hold.
        longest = 2**(n - 2) if turns else 2**(n - 1)
        if delay < 1 or delay > longest or delay & (delay - 1):
            raise ValueError(f"Butterfly: a delay of {delay} at 2^{n} points, turns {turns}")
        self.sink = sink = stream.Endpoint(pipeline.element(n, bits_in))
        self.source = source = stream.Endpoint(pipeline.element(n, bits_out))
        place = log2_int(delay)

        # The stage rule: everything below moves with an element.
        enable = pipeline.clocked(self, sink, source)

        # The input x: the element, or with `turns` the second of a pair whose
        # k1 is high turned by -j, (im, -re). The turn's negation is folded
        # into the sums below, so that no carry chain of its own stands in
        # front of theirs (ARCH-062): xr is x's real part, yi its imaginary
        # part but for the turn's sign, which only a second element of a pair
        # can have.
        second = sink.pos[place]
        turned = Signal()
        xr = Signal((bits_out, True))
        yi = Signal((bits_out, True))
        self.comb += [xr.eq(sink.re), yi.eq(sink.im)]
        if turns:
            self.comb += [
                turned.eq(second & sink.pos[place + 1]),
                If(turned, xr.eq(sink.im), yi.eq(sink.re)),
            ]

        # The delay line: what goes in, and d, what it took D elements
        # ago at this place.
        store = Signal(2 * bits_out)
        kept = self._line(delay, store, sink.pos, enable)
        dr = Signal((bits_out, True))
        di = Signal((bits_out, True))
        self.comb += Cat(dr, di).eq(kept)

        # The sum and the difference of d and x, one bit wider; halved,
        # rounded half up, past fixed.MAX_BITS. Turned, x's imaginary part
        # is -yi: its sum with di is the difference with yi, and its
        # difference the sum. No component is ever the most negative of
        # its width (fixed.py), so the turn is exact.
        sums = [Signal((bits_out + 1, True)) for _ in range(4)]
        self.comb += [sums[0].eq(dr + xr), sums[1].eq(di + yi),
                      sums[2].eq(dr - xr), sums[3].eq(di - yi)]
        if halve:
            sums = [(v + 1) >> 1 for v in sums]
        if turns:
            plus, minus = sums[1], sums[3]
            sums[1], sums[3] = Signal.like(plus), Signal.like(minus)
            self.comb += [
                sums[1].eq(Mux(turned, minus, plus)),
                sums[3].eq(Mux(turned, plus, minus)),
            ]

        # The first of a pair goes into the line and the difference held
        # leaves; the second's sum leaves and its difference goes in.
        self.comb += If(second,
            store.eq(Cat(sums[2][:bits_out], sums[3][:bits_out])),
        ).Else(
            store.eq(Cat(xr, yi)),
        )
        self.sync += If(enable,
            source.pos.eq(sink.pos - delay),
            If(second,
                source.re.eq(sums[0]), source.im.eq(sums[1]),
            ).Else(
                source.re.eq(dr), source.im.eq(di),
            ),
        )

    def _line(self, delay, store, pos, enable):
        """The delay line of `delay` words, written with `store` at the
        element's place, pos modulo `delay`, in a clock with `enable`.
        Returns the word it held at that place: a register for one word,
        LUT RAM read without a clock, or block RAM read ahead through its
        output register."""
        # One word: a register.
        if delay == 1:
            kept = Signal(len(store), reset_less=True)
            self.sync += If(enable, kept.eq(store))
            return kept

        # A memory, written at the element's place.
        place = log2_int(delay)
        self.line = Memory(len(store), delay)
        self.specials += self.line
        lutram = delay <= BUTTERFLY_LUTRAM_DEPTH
        write = self.line.get_port(write_capable=True, read_capable=lutram, async_read=lutram)
        self.specials += write
        self.comb += [write.adr.eq(pos[:place]), write.we.eq(enable), write.dat_w.eq(store)]
        if lutram:
            return write.dat_r

        # Block RAM: read for the place DSP_READ_AHEAD elements ahead.
        ahead = Signal(place)
        self.comb += ahead.eq(pos + pipeline.DSP_READ_AHEAD)
        return pipeline.read_ahead(self, self.line, ahead, enable)
