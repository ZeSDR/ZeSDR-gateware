#
# instants.py: the samples paired into instants, each with its time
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
# The data port's Instants: one word of sample_rx an instant, the samples of
# both channels that belong to one count of the time base (ARCH-021), the
# pairing written once. The time base is the port's (ARCH-022): it counts the
# words of a run from 0 and is held at 0 between runs (REQ-IQ-002).
#
# A word is made at every end of an instant while a direction is on, and
# once more at the first end after both went off: the closing word, `rx` 0,
# samples 0, the next time. The setting latch applies where an instant
# ends, so the mode never changes inside one.
#
# Written for sys and renamed into rfic by DataPort, as the library's
# TimeBase inside it is.

from migen import Case, If, Module, Record, Signal
from litex.soc.interconnect import stream

from bitqan.common.time_base import TimeBase
from bitqan.rfic.layouts import (RFIC_BOTH_CHANNELS, RFIC_CHANNEL_1, RFIC_CHANNEL_2, RFIC_CHANNELS,
                                 direction_on, port_word, run, sample_rx)
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS


class Instants(Module):
    """Pair the samples into instants and give each its time.

    Streams:
        port_word (layouts.port_word, in, rfic): the sample with its marks,
            in every clock; `valid` and `ready` are not used.
        sample_rx (layouts.sample_rx, out, rfic): one word an instant,
            from registers; its `ready` is read by nothing (System drives
            it with the constant 1, ARCH-008).

    Signals:
        rx, tx (2 each, in, rfic): the mode's masks in force, the latch's
            registers.
        time (64, out, rfic): the time base's count, for row 22: the same
            register as sample_rx.time.

    Records:
        run (layouts.run, out, rfic): `between`, a register, 1 after
            reset: the port is between runs.

    No register of the bus. Clock domain: rfic (written as sys).
    """

    def __init__(self):
        """Builds the pairing and the time base."""
        self.port_word = stream.Endpoint(port_word)
        self.sample_rx = stream.Endpoint(sample_rx)
        self.rx = Signal(RFIC_CHANNELS)
        self.tx = Signal(RFIC_CHANNELS)
        self.run = Record(run)
        word_in, word = self.port_word, self.sample_rx

        # What it keeps: channel 1's sample (no reset), and whether a run is
        # open (reset to 0); `valid` is the endpoint's own, reset to 0.
        held_i = Signal(RFIC_SAMPLE_BITS, reset_less=True)
        held_q = Signal(RFIC_SAMPLE_BITS, reset_less=True)
        running = Signal()
        on = Signal()
        made = Signal()
        self.comb += [
            on.eq(direction_on(self.rx, self.tx)),
            made.eq(word_in.whole & (on | running)),
        ]

        # Channel 1's sample is kept where it opens an instant, while on.
        self.sync += If(word_in.opens & on, held_i.eq(word_in.i), held_q.eq(word_in.q))

        # Where an instant ends a word is made if on, or once more to close
        # a run; `running` takes "on" there.
        self.sync += [
            word.valid.eq(made),
            If(word_in.whole, running.eq(on)),
        ]

        # The word's fields, taken with it: the mask in force and the
        # samples by it, 0 for a channel not in it.
        self.sync += If(made,
            word.rx.eq(self.rx),
            word.i0.eq(0), word.q0.eq(0), word.i1.eq(0), word.q1.eq(0),
            Case(self.rx, {
                RFIC_BOTH_CHANNELS: [word.i0.eq(held_i), word.q0.eq(held_q),
                            word.i1.eq(word_in.i), word.q1.eq(word_in.q)],
                RFIC_CHANNEL_1: [word.i0.eq(word_in.i), word.q0.eq(word_in.q)],
                RFIC_CHANNEL_2: [word.i1.eq(word_in.i), word.q1.eq(word_in.q)],
            }),
        )

        # The time base: a step with every word, its own register; held at
        # 0 while no direction is on and no run is open, its clear winning
        # over a step (the closing word's clock).
        self.submodules.time_base = TimeBase()
        self.time = self.time_base.now
        self.comb += [
            self.time_base.step.eq(word.valid),
            self.time_base.clear.eq(~on & ~running),
            word.time.eq(self.time_base.now),
        ]

        # Between runs: set where the time base is cleared, cleared with
        # the first step after it, so that it is high in the clocks in which
        # the count reads 0 for no word of a run yet, the first word's
        # clock included (the record's layout). Its reset is 1, as the
        # count's is 0; the record is the register's output.
        between = Signal(reset=1)
        self.sync += If(self.time_base.clear, between.eq(1)).Elif(self.time_base.step,
                                                                   between.eq(0))
        self.comb += self.run.between.eq(between)
