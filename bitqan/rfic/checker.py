#
# checker.py: received samples compared with the chip's test sequence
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
# The data port's TestChecker: every sample of the port compared with the
# chip's test sequence, for a test of a given length (REQ-RAD-009). The source
# of the sequence is the chip: its built-in self-test, or its data port
# loopback returning what TestGenerator sends. Its counts are events of row 23,
# counted in sys; `done` follows the last word by RFIC_DONE_DELAY clocks, so
# that the counts reach sys before it does.
#
# A sample gives a state: its upper 12 bits are I, its lower 4 bits 3 to 0
# of the reversed Q. A channel's first sample seeds it; every later one is
# a word, bad if it is not sound or not the successor of the channel's kept
# state. After one bad word the checker goes on from its prediction, so a
# single bad word counts once; after a second in a row it starts again
# from the stream, which has slipped.
#
# A word follows its channel's kept state where its upper 15 bits are the
# kept state's lower 15 and its bit 0 the kept state's parity bit
# (next_bit). Each channel judges the sample against its own registers,
# and the sample's channel only chooses which channel takes its verdict:
# the comparison waits neither for the choice of the channel nor for the
# successor, so that the checker's loop stays within ARCH-062's limit.
#
# Written for sys and renamed into rfic by DataPort.

from types import SimpleNamespace

from migen import Array, Cat, If, Module, Signal
from migen.genlib.fsm import FSM, NextState
from migen.genlib.misc import WaitTimer
from litex.soc.interconnect import stream

from bitqan.rfic.generator import next_bit, reversed_bits
from bitqan.rfic.layouts import RFIC_CHANNELS, RFIC_DONE_DELAY, RFIC_TEST_LENGTH_BITS, port_word
from bitqan.rfic.sequence import RFIC_SEQUENCE_I_SHIFT, RFIC_SEQUENCE_STATE_BITS

# The bits of I that a sound sample's Q repeats: I's lower 8, the state's
# bits 11 to 4.
RFIC_SOUND_BITS = 8


class TestChecker(Module):
    """Compare received samples with the test sequence, for a test of a
    given length.

    Streams:
        port_word (layouts.port_word, in, rfic): the sample of this clock:
            i, q, ch, frame_bad; `valid` and `ready` are not used.

    Signals:
        go (1, in, rfic): the setting in force: a test runs.
        length (32, in, rfic): the setting in force: its words; 0 until
            `go` falls.
        word (1, out, rfic): a word was compared; an event, a register.
        error (1, out, rfic): it differed; an event, a register.
        frame_error (1, out, rfic): a sample of the test had wrong frame
            bits; an event, a register.
        done (1, out, rfic): `length` words were compared,
            RFIC_DONE_DELAY clocks ago; a register.

    No register of the bus. Clock domain: rfic (written as sys).
    """

    def __init__(self):
        """Builds the checker."""
        self.port_word = stream.Endpoint(port_word)
        self.go = Signal()
        self.length = Signal(RFIC_TEST_LENGTH_BITS)
        self.word = Signal()
        self.error = Signal()
        self.frame_error = Signal()
        self.done = Signal()
        sample = self.port_word

        # The sample's state and whether it is sound: the sample's alone.
        reversed_q = reversed_bits(sample.q)
        state = Signal(RFIC_SEQUENCE_STATE_BITS)
        sound = Signal()
        self.comb += [
            state.eq(Cat(reversed_q[:RFIC_SEQUENCE_I_SHIFT], sample.i)),
            sound.eq((sample.i[:RFIC_SOUND_BITS] == reversed_q[RFIC_SEQUENCE_I_SHIFT:]) &
                     (state != 0)),
        ]

        # Each channel's verdict on the sample, from its own registers: the
        # sample bad against the channel's kept state and its successor, and
        # whether the channel goes on from the sample. The channel chooses only
        # which channel takes the verdict and which event it gives, at the end
        # of the path (ARCH-062).
        top = RFIC_SEQUENCE_STATE_BITS - 1
        channels = [SimpleNamespace(
            kept=Signal(RFIC_SEQUENCE_STATE_BITS, reset_less=True, name=f"kept{c}"),
            seeded=Signal(name=f"seeded{c}"), missed=Signal(name=f"missed{c}"),
            bad=Signal(name=f"bad{c}"), restart=Signal(name=f"restart{c}"),
            mine=Signal(name=f"mine{c}")) for c in range(RFIC_CHANNELS)]
        for k in channels:
            self.comb += [
                k.bad.eq(~sound | (state[1:] != k.kept[:top]) | (state[0] != next_bit(k.kept))),
                k.restart.eq(~k.seeded | ~k.bad | k.missed),
            ]

        # A test starts where `go` rises: the words left take the length,
        # both channels are unseeded. The word that takes `left` to 0 ends
        # the comparing; with a length of 0 none does. Whether `left` is 1
        # and whether it is 0 are registers set with it, so that neither
        # the state's decision nor `left`'s enable waits for a comparison
        # of its 32 bits.
        go_before = Signal()
        start = Signal()
        left = Signal(RFIC_TEST_LENGTH_BITS)
        left_one = Signal()
        left_zero = Signal(reset=1)
        self.sync += go_before.eq(self.go)
        self.comb += start.eq(self.go & ~go_before)
        compared = Signal()
        self.submodules.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            If(start, NextState("COMPARING")),
        )
        fsm.act("COMPARING",
            If(~self.go, NextState("IDLE")).Elif(compared & left_one, NextState("FINISHED")),
        )
        fsm.act("FINISHED",
            If(~self.go, NextState("IDLE")),
        )
        comparing = Signal()
        self.comb += comparing.eq(fsm.ongoing("COMPARING") & self.go)
        self.sync += If(start,
            left.eq(self.length),
            left_one.eq(self.length == 1),
            left_zero.eq(self.length == 0),
            *[k.seeded.eq(0) for k in channels], *[k.missed.eq(0) for k in channels],
        ).Elif(compared & ~left_zero,
            left.eq(left - 1),
            left_one.eq(left == 2),
            left_zero.eq(left_one),
        )

        # While comparing: a channel's first sample seeds it; every later
        # one is a word, and a bad one an error. The kept state goes on
        # from the stream after a good word or a second bad one, from the
        # prediction after a first.
        seeded = Array(k.seeded for k in channels)
        bad = Array(k.bad for k in channels)
        self.comb += compared.eq(comparing & seeded[sample.ch])
        self.sync += [
            self.word.eq(compared),
            self.error.eq(compared & bad[sample.ch]),
        ]
        for c, k in enumerate(channels):
            self.comb += k.mine.eq(comparing & (sample.ch == c))
            self.sync += If(k.mine,
                k.seeded.eq(1),
                If(k.restart,
                    k.kept.eq(state),
                ).Else(
                    k.kept.eq(Cat(next_bit(k.kept), k.kept[:top])),
                ),
                If(k.seeded,
                    k.missed.eq(k.bad & ~k.missed),
                ),
            )

        # Wrong frame bits count from the start until `go` falls, after
        # the last word too.
        self.sync += self.frame_error.eq(
            (fsm.ongoing("COMPARING") | fsm.ongoing("FINISHED")) & self.go & sample.frame_bad)

        # `done`: RFIC_DONE_DELAY clocks after the last word's event, down
        # with `go`.
        self.submodules.delay = delay = WaitTimer(RFIC_DONE_DELAY - 1)
        self.comb += delay.wait.eq(fsm.ongoing("FINISHED"))
        self.sync += self.done.eq(delay.done & self.go)
