#
# turn.py: which clock carries which channel, in step with the chip's frame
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
# The data port's Turn: with two channels the port's turn says which clock
# carries channel 1's sample and which channel 2's, and so where an instant
# begins and ends. The turn is brought into step with the chip's receive frame
# the first time the frame turns against it, and is not held again while they
# agree: a turn in step gives a transmit set the same slot of the chip's clock
# of sample sets after every reset of the chip (REQ-RAD-009). A frame whose two
# bits disagree never holds it, and while the frame stands the turn keeps its
# step. With one channel every sample ends an instant.
#
# A word that the front end gathered across a step of its phase
# (port_rx's `split`, ARCH-132) holds pieces of two samples: it is a slip
# too, in no instant whatever the turn, and the next turn is 0, as the
# frame rose in it and the word after it is channel 1's.
#
# A slip is an event for rfic_turn_slips only once the turn has aligned in the
# run: while a direction is on, and after the chip's frame has turned once
# since a direction came on: with two channels a regular frame, with one a
# sound one, high with I and low with Q. The chip's frame stands while the chip
# does not receive and starts to turn when it does, which it starts on the
# port's enable after a direction is on; the turn's first alignment to it loses
# no sample of the chip's receive and is not counted. Neither is a slip with
# both directions off: no instant is made of the samples then. The turn comes
# into step all the same.
#
# The pairing is by the turn, not by the frame (ARCH-021): the turn is
# what both directions and the time base count by. port_word's `ch` is the
# frame's own statement, for the test and the capture, which look at the
# chip.
#
# Written for sys and renamed into rfic by DataPort.

from migen import If, Module, Mux, Signal
from litex.soc.interconnect import stream

from bitqan.rfic.layouts import direction_on, port_rx, port_word


class Turn(Module):
    """The port's turn and its lock, and the marks of every sample.

    Streams:
        port_rx (layouts.port_rx, in, rfic): the front end's word, in
            every clock, `split` among its fields; `valid` and `ready`
            are not used.
        port_word (layouts.port_word, out, rfic): the same sample a clock
            later with its channel, its frame's verdict and the marks
            `opens` and `whole`; registers; `valid` is the constant 1.

    Signals:
        single (1, in, rfic): the port's kind in force, the latch's
            register: 1 one channel, 0 two.
        rx2 (1, in, rfic): with one channel, the configured receive
            channel in force, for `ch`.
        rx, tx (2 each, in, rfic): the masks in force, the latch's
            registers: a direction is on while either is not 0.
        turn (1, out, rfic): the channel the turn gives the sample in
            port_rx in this clock, 0 channel 1; a register.
        slip (1, out, rfic): the turn was held for a clock while a
            direction is on, after the frame's first turn since it came
            on: an event for row 23; a register.

    port_word.whole is also the setting latch's `apply`. No register of
    the bus. Clock domain: rfic (written as sys).
    """

    def __init__(self):
        """Builds the turn."""
        self.port_rx = stream.Endpoint(port_rx)
        self.port_word = stream.Endpoint(port_word)
        self.single = Signal()
        self.rx2 = Signal()
        self.rx = Signal(2)
        self.tx = Signal(2)
        self.turn = Signal()
        self.slip = Signal()

        # The control registers, reset to 0: the frame bit of the clock
        # before, the marks, and whether the frame has turned since a
        # direction came on.
        last = Signal()
        aligned = Signal()
        opens = Signal()
        whole = Signal()
        sample, word = self.port_rx, self.port_word

        # Two channels: the frame is regular where its two bits agree and
        # differ from the clock before; it names channel 1 while high. A
        # slip is a regular frame that names another channel than the turn:
        # the frame's channel is the inverse of frame_i, so it differs from
        # the turn where frame_i equals it. With one channel a frame is
        # regular where it is sound: high with I, low with Q.
        regular = Signal()
        turned = Signal()
        slip = Signal()
        begins = Signal()
        ends = Signal()
        self.comb += [
            regular.eq((sample.frame_i == sample.frame_q) & (sample.frame_i != last)),
            turned.eq(Mux(self.single, sample.frame_i & ~sample.frame_q, regular)),
            slip.eq(~self.single & regular & (sample.frame_i == self.turn)),
        ]

        # A split word is in no instant: it neither begins nor ends one,
        # and counts as a slip, in either kind.
        split = sample.split
        self.comb += [
            begins.eq(~self.single & ~split & (self.turn == slip)),
            ends.eq(~split & (self.single | (self.turn & ~slip))),
        ]

        # Into the registers: the turn goes on to channel 2 after a sample
        # that begins an instant and back to channel 1 after any other, so
        # a slip holds it for one clock, and after a split word it is at
        # channel 1; with one channel it stays at 1. The slip is an event
        # only while a direction is on and the frame has turned before in
        # the run: the first alignment is no loss.
        on = Signal()
        self.comb += on.eq(direction_on(self.rx, self.tx))
        self.sync += [
            self.turn.eq(begins),
            self.slip.eq((slip | split) & on & aligned),
            aligned.eq(on & (aligned | turned)),
            last.eq(sample.frame_i),
            opens.eq(begins),
            whole.eq(ends),
        ]

        # The sample and what the frame says of it: with two channels its
        # channel is the inverse of frame_i and its frame bad where the two
        # bits differ; with one the configured channel, and bad unless high
        # with I and low with Q.
        self.sync += [
            word.i.eq(sample.i),
            word.q.eq(sample.q),
            If(self.single,
                word.ch.eq(self.rx2),
                word.frame_bad.eq(~sample.frame_i | sample.frame_q),
            ).Else(
                word.ch.eq(~sample.frame_i),
                word.frame_bad.eq(sample.frame_i != sample.frame_q),
            ),
        ]
        self.comb += [
            word.valid.eq(1),
            word.opens.eq(opens),
            word.whole.eq(whole),
        ]
