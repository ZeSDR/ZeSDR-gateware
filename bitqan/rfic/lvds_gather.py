#
# lvds_gather.py: two cycles' LVDS pieces into one word, in step with RX_FRAME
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
#
# The data port's LvdsGather, the front end's module of rfic, DATA_CLK
# divided by two (ARCH-132): the pieces of two cycles of DATA_CLK into one word
# of port_rx, a clock of rfic one channel's sample, and the bit that shows the
# port's clock running (row 27).
#
# The deserialisers give in every clock four pieces a line, t0 to t3,
# taken on a rising, a falling, a rising and a falling edge. A cycle is a
# falling edge's piece, I, and the rising edge's after it, Q, as the chip
# sends them (UG-570, figure 81): with the word before kept, the last three
# whole cycles are its t1 and t2 (c - 2), its t3 and this word's t0
# (c - 1), and this word's t1 and t2 (c); this word's t3 waits for the
# next.
#
# rfic's edges fall on every second edge of DATA_CLK, in a step that the
# divider took when the clock started, which the chip's frame does not
# know. RX_FRAME rises only where a word of channel 1, or of the one
# channel, begins (UG-570, figure 81, its pulse train of 50 % duty cycle):
# the phase finds the chip's step at the frame's first rise and keeps it
# while the two agree. In every clock:
#
#   phase 0: the word is cycles c - 1 and c; phase 1: c - 2 and c - 1
#   split:   the frame rose inside the word just gathered, its pieces of
#            two samples: in c with phase 0, in c - 1 with phase 1
#   phase:   0 where the frame rose in c - 1, 1 where it rose in c, kept
#            where it did not rise
#
# A step of the phase splits one word, which Turn takes as a slip
# (rfic_turn_slips, once the turn has aligned in a run). A frame that
# stands, between receive runs and with transmit alone, keeps the phase.
#
# Every output is a register (IF-002): the word, split and phase one
# level of logic behind the deserialisers' registers, a clock after
# them.

from migen import Cat, Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.rfic.layouts import (RFIC_DOMAIN, RFIC_LVDS_PIECE_BITS, lvds_pieces, lvds_word,
                                 port_rx)


class LvdsGather(LiteXModule):
    """Two cycles' pieces into one word, in step with RX_FRAME, and the bit
    that shows the port's clock running.

    Streams:
        port_rx (layouts.port_rx, out, rfic): the gathered word, in every
            clock: registers; `valid` is the constant 1, `ready` is not
            used. `i` and `q` are the two cycles' pieces, the first's the
            most significant; `frame_i` and `frame_q` the frame taken with
            I in the first and in the second cycle; `split` the word's
            pieces are of two samples.

    Signals:
        word (layouts.lvds_word, in, rfic): the deserialisers' registers,
            four pieces a line.
        phase (1, out, rfic): which two cycles make a word; a control
            register, reset to 0.
        beat (1, out, rfic): a register inverted in every clock, without
            a reset.

    No register of the bus. Clock domain: rfic, made by LvdsPins; its
    reset is DataPort's (row 17).
    """

    def __init__(self):
        """Builds the gather."""
        self.word = Record(lvds_word)
        self.port_rx = stream.Endpoint(port_rx)
        self.phase = Signal()
        self.beat = Signal(reset_less=True)
        sync = getattr(self.sync, RFIC_DOMAIN)

        # The word before, kept without a reset and read through a record
        # of its own.
        kept = Signal(len(self.word.raw_bits()), reset_less=True)
        last = Record(lvds_word)
        sync += kept.eq(self.word.raw_bits())
        self.comb += last.raw_bits().eq(kept)

        # The last three whole cycles, each an I piece taken on a falling
        # edge and the Q piece on the rising edge after it.
        older, before, now = Record(lvds_pieces), Record(lvds_pieces), Record(lvds_pieces)
        for cycle, fall, rise in ((older, last.t1, last.t2), (before, last.t3, self.word.t0),
                                  (now, self.word.t1, self.word.t2)):
            self.comb += [
                cycle.i.eq(fall[:RFIC_LVDS_PIECE_BITS]),
                cycle.q.eq(rise[:RFIC_LVDS_PIECE_BITS]),
                cycle.frame.eq(fall[RFIC_LVDS_PIECE_BITS]),
            ]

        # Where the frame rises: in c - 1 or in c; the two cannot both
        # hold.
        rise_before = Signal()
        rise_now = Signal()
        self.comb += [
            rise_before.eq(before.frame & ~older.frame),
            rise_now.eq(now.frame & ~before.frame),
        ]

        # The word's two cycles by the phase in force.
        first = Record(lvds_pieces)
        second = Record(lvds_pieces)
        self.comb += [
            first.raw_bits().eq(Mux(self.phase, older.raw_bits(), before.raw_bits())),
            second.raw_bits().eq(Mux(self.phase, before.raw_bits(), now.raw_bits())),
        ]

        # Into the registers: the word, the first cycle's pieces the most
        # significant; whether the frame rose inside it; the phase, moved
        # to where the frame rose.
        word = self.port_rx
        split = Signal()
        sync += [
            word.i.eq(Cat(second.i, first.i)),
            word.q.eq(Cat(second.q, first.q)),
            word.frame_i.eq(first.frame),
            word.frame_q.eq(second.frame),
            split.eq(Mux(self.phase, rise_before, rise_now)),
            self.phase.eq(Mux(rise_before, 0, Mux(rise_now, 1, self.phase))),
            self.beat.eq(~self.beat),
        ]
        self.comb += [
            word.valid.eq(1),
            word.split.eq(split),
        ]
