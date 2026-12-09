#
# rgmii_tx.py: a stream of bytes onto the RGMII transmit pins, with TXC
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
# RGMIITransmit: the core's bytes onto TXD and TX_CTL, with TXC. Part of the
# port's own PHY (ARCH-033); all in eth_tx. Its options, each a fact of the
# module:
#
#   - TXC leaves through an output cell of its own on eth_tx, the data's
#     clock, so that clock and data have the same cell and the same clock
#     network and leave edge-aligned.
#   - No delay is added on transmit: the PHY chip delays TXC by 2 ns
#     itself, its TXDLY strap high.
#   - 1000 Mbit/s only: a byte in every clock, both edges.
#
# The core's PHY-side port is combinational, out of its gap stage; the
# rank of registers in front of the cells is the stage that registers it
# (IF-002). The sink never holds: a clock without a byte inside a frame
# cuts the frame on the wire.

from migen import ClockSignal, Module, Signal
from litex.build.io import DDROutput
from litex.soc.interconnect import stream

from bitqan.phy.layouts import PHY_BYTE_BITS, phy_bytes

# A byte's low nibble leaves on the rising edge, its high one on the
# falling edge.
RGMII_TX_NIBBLE_BITS = 4


class RGMIITransmit(Module):
    """A stream of bytes onto the RGMII transmit pins, in eth_tx.

    Parameters:
        pads:       the board's `eth` pads: `tx_data` (4), `tx_ctl`.
        clock_pads: the board's `eth_clocks` pads: `tx`, TXC.

    Streams:
        sink (phy_bytes, in, eth_tx): from the core's last stage. `ready`
                   is the constant 1; `error`, `be` and `last` are not
                   read. TX_ER is never signalled.

    No register block. Clock domain: eth_tx. A byte offered in clock n has
    its low nibble on the pins from edge n + 2 on, its high nibble from
    the falling edge behind it.
    """

    def __init__(self, pads, clock_pads):
        """Builds the transmit side; the parameters are the class's."""
        self.sink = sink = stream.Endpoint(phy_bytes)

        # The sink never holds.
        self.comb += sink.ready.eq(1)

        # Step 1: the byte and its `valid` into registers; the data has no
        # reset (RST-001).
        valid = Signal()
        data = Signal(PHY_BYTE_BITS, reset_less=True)
        self.sync.eth_tx += [
            valid.eq(sink.valid),
            data.eq(sink.data),
        ]

        # Step 2: the output cells, all on eth_tx: TXD's low nibble on the
        # rising edge and its high nibble on the falling one; TX_CTL is
        # TX_EN on both edges; TXC is 1 and 0, the clock beside its data.
        clock = ClockSignal("eth_tx")
        self.specials += [
            DDROutput(data[:RGMII_TX_NIBBLE_BITS], data[RGMII_TX_NIBBLE_BITS:], pads.tx_data,
                      clock),
            DDROutput(valid, valid, pads.tx_ctl, clock),
            DDROutput(1, 0, clock_pads.tx, clock),
        ]
