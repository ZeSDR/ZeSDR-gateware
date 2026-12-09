#
# transmit.py: the transmit source chosen, its instants a channel a clock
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
# The data port's Transmit: the transmit source chosen by the setting tx_source
# with LiteX's stream.Multiplexer, and its instants given to the output cells a
# channel a clock. Neither sink ever waits (ARCH-008): both are taken in every
# clock, selected or not, and their `ready` is the constant 1.
#
# A channel is sent only if both the word's mask and the mode's have it;
# any other channel is zeros. With two channels a word is taken in the
# clocks in which the turn is 0, the clock after a word of sample_rx, so
# the IQ stream's answer always meets it (ARCH-025): channel 1 goes to
# the pins in the next clock, channel 2 is kept for the one after. The
# frame follows the turn in every clock, with or without a word, so
# TX_FRAME is never out of step with the data.
#
# Written for sys and renamed into rfic by DataPort.

from migen import Cat, If, Module, Mux, Signal
from litex.soc.interconnect import stream

from bitqan.rfic.layouts import (RFIC_CHANNELS, RFIC_TX_PRBS, RFIC_TX_SOURCE_BITS,
                                 RFIC_TX_STREAM, port_tx, sample_tx)
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS

# The multiplexer's sinks: one for every value of tx_source but the last,
# which, like the first, connects nothing that offers a word.
RFIC_TX_SOURCES = RFIC_TX_STREAM + 1


class Transmit(Module):
    """Choose the transmit source and give its instants to the output
    cells, a channel a clock.

    Streams:
        sample_tx (layouts.sample_tx, in, rfic): the IQ stream's instants;
            `ready` is the constant 1.
        test_tx (layouts.sample_tx, in, rfic): the test generator's
            instants; `ready` is the constant 1.
        port_tx (layouts.port_tx, out, rfic): the output cells' word,
            registers without a reset; `valid` is the constant 1.

    Signals:
        tx_source (2, in, rfic): the setting in force: RFIC_TX_ZEROS,
            RFIC_TX_PRBS, RFIC_TX_STREAM; 3 gives zeros.
        tx (2, in, rfic): the mode's transmit mask in force.
        single (1, in, rfic): the port's kind in force.
        turn (1, in, rfic): Turn's register.

    No register of the bus. Clock domain: rfic (written as sys).
    """

    def __init__(self):
        """Builds the selection and the output register."""
        self.sample_tx = stream.Endpoint(sample_tx)
        self.test_tx = stream.Endpoint(sample_tx)
        self.port_tx = stream.Endpoint(port_tx)
        self.tx_source = Signal(RFIC_TX_SOURCE_BITS)
        self.tx = Signal(RFIC_CHANNELS)
        self.single = Signal()
        self.turn = Signal()

        # The source: sink 0 (RFIC_TX_ZEROS) is offered nothing, sink 1 the
        # test sequence, sink 2 sample_tx; the source is always taken, and
        # the two sinks of the module take every word themselves
        # (ARCH-008).
        self.submodules.select = select = stream.Multiplexer(sample_tx, RFIC_TX_SOURCES)
        self.comb += [
            select.sel.eq(self.tx_source),
            self.test_tx.connect(getattr(select, f"sink{RFIC_TX_PRBS}"), omit={"ready"}),
            self.sample_tx.connect(getattr(select, f"sink{RFIC_TX_STREAM}"), omit={"ready"}),
            select.source.ready.eq(1),
            self.test_tx.ready.eq(1),
            self.sample_tx.ready.eq(1),
            self.port_tx.valid.eq(1),
        ]

        # A channel is sent if a word is offered and both masks have it;
        # one that is not sent is zeros.
        word = select.source
        sent = Signal(RFIC_CHANNELS)
        channel = [Signal(2 * RFIC_SAMPLE_BITS) for _ in range(RFIC_CHANNELS)]
        self.comb += [
            sent.eq(Mux(word.valid, word.tx & self.tx, 0)),
            channel[0].eq(Mux(sent[0], Cat(word.i0, word.q0), 0)),
            channel[1].eq(Mux(sent[1], Cat(word.i1, word.q1), 0)),
        ]

        # The output register and channel 2's sample kept for the next
        # clock, neither with a reset: with one channel the sent channel
        # (TX1 if both masks had both) and the frame high for I, low for Q;
        # with two, channel 1 and the frame high where the turn is 0, the
        # kept channel 2 and the frame low where it is 1.
        kept = Signal(2 * RFIC_SAMPLE_BITS, reset_less=True)
        out = Signal(2 * RFIC_SAMPLE_BITS, reset_less=True)
        frame_i = Signal(reset_less=True)
        frame_q = Signal(reset_less=True)
        self.sync += [
            If(self.single,
                out.eq(Mux(sent[0], channel[0], channel[1])),
                frame_i.eq(1),
                frame_q.eq(0),
            ).Elif(~self.turn,
                out.eq(channel[0]),
                kept.eq(channel[1]),
                frame_i.eq(1),
                frame_q.eq(1),
            ).Else(
                out.eq(kept),
                kept.eq(0),
                frame_i.eq(0),
                frame_q.eq(0),
            ),
        ]
        self.comb += [
            Cat(self.port_tx.i, self.port_tx.q).eq(out),
            self.port_tx.frame_i.eq(frame_i),
            self.port_tx.frame_q.eq(frame_q),
        ]
