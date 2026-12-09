#
# generator.py: the chip's test sequence as transmit instants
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
# The data port's TestGenerator: the AD936x's test sequence (sequence.py) as
# words of test_tx, for the chip's data port loopback (REQ-RAD-009). It answers
# every word of sample_rx one clock later, exactly as the IQ stream does, so
# that Transmit takes the test sequence where it takes sample_tx.
#
# next_state(), with its new bit next_bit(), and sample_of() are the
# sequence's functions as gateware; the test checker takes them from
# here.
#
# Written for sys and renamed into rfic by DataPort.

from functools import reduce
from operator import xor

from migen import Cat, If, Module, Signal
from litex.soc.interconnect import stream

from bitqan.rfic.layouts import RFIC_BOTH_CHANNELS, RFIC_TX_PRBS, RFIC_TX_SOURCE_BITS, sample_tx
from bitqan.rfic.sequence import (RFIC_SAMPLE_BITS, RFIC_SEQUENCE_I_SHIFT, RFIC_SEQUENCE_PARITY,
                                  RFIC_SEQUENCE_STARTS, RFIC_SEQUENCE_STATE_BITS)


def next_bit(state):
    """The new bit 0 of the state after a state, as gateware: the parity of
    the bits of RFIC_SEQUENCE_PARITY.

    state: a Migen value of 16 bits. Returns a Migen value of 1 bit."""
    return reduce(xor, [state[k] for k in range(RFIC_SEQUENCE_STATE_BITS)
                        if RFIC_SEQUENCE_PARITY >> k & 1])


def next_state(state):
    """The state after a state, as gateware: shifted up by one, its new bit
    0 next_bit().

    state: a Migen value of 16 bits. Returns a Migen value of 16 bits."""
    return Cat(next_bit(state), state[:RFIC_SEQUENCE_STATE_BITS - 1])


def reversed_bits(value):
    """A value's bits in reversed order, as gateware: wires, no logic.

    value: a Migen value. Returns a Migen value of the same width."""
    return Cat(*[value[k] for k in reversed(range(len(value)))])


def sample_of(state):
    """The sample a state gives, as gateware: I its upper 12 bits, Q its
    lower 12 bits reversed.

    state: a Migen value of 16 bits. Returns (i, q), Migen values of 12
    bits."""
    return state[RFIC_SEQUENCE_I_SHIFT:], reversed_bits(state[:RFIC_SAMPLE_BITS])


class TestGenerator(Module):
    """The chip's test sequence as transmit instants.

    Streams:
        test_tx (layouts.sample_tx, out, rfic): an instant of the sequence,
            `tx` both channels; `valid` a register, the fields wires from
            the states; its `ready` is not looked at.

    Signals:
        instant (1, in, rfic): sample_rx.valid, a register of Instants.
        tx_source (2, in, rfic): the setting tx_source in force, a
            register of the setting latch; the generator runs while it is
            RFIC_TX_PRBS.

    No register of the bus. Clock domain: rfic (written as sys).
    """

    def __init__(self):
        """Builds the two states and the answer."""
        self.test_tx = stream.Endpoint(sample_tx)
        self.instant = Signal()
        self.tx_source = Signal(RFIC_TX_SOURCE_BITS)
        word = self.test_tx

        # The two states, a channel each, from their start values.
        states = [Signal(RFIC_SEQUENCE_STATE_BITS, reset=start) for start in RFIC_SEQUENCE_STARTS]

        # The answer, a clock after the instant while the source in force
        # is the test sequence; the states go on after a word they gave.
        # The comparison is the module's, behind the latch's register
        # (REG-001).
        self.sync += [
            word.valid.eq(self.instant & (self.tx_source == RFIC_TX_PRBS)),
            If(word.valid, *[state.eq(next_state(state)) for state in states]),
        ]

        # The word's fields: both channels, the states' bits in another
        # order.
        (i0, q0), (i1, q1) = (sample_of(state) for state in states)
        self.comb += [
            word.tx.eq(RFIC_BOTH_CHANNELS),
            word.i0.eq(i0), word.q0.eq(q0),
            word.i1.eq(i1), word.q1.eq(q1),
        ]
