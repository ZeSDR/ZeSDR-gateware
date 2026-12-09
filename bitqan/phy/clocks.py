#
# clocks.py: the Ethernet port's two clocks, and the PHY's reset pin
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
# RGMIIClocks: the clock half of the library's clock domain, twice. It has no
# logic of its own in any domain; the two resets' synchronisers are crossings
# and are EthernetPort's (rows 8 and 9).
#
#   eth_rx   RXC through its input buffer onto a global buffer, as the
#            library has a clock from a pin. Its period, 8 ns, is set on
#            the pin by the receive pin group, never on the net.
#   eth_tx   LiteX's S7PLL on eth_rx, one output at RGMII_CLK_FREQ and
#            phase 0 on a global buffer: TXC leaves through a cell on
#            eth_tx itself (rgmii_tx.py), so no second, phase-shifted
#            output is made. Vivado derives its clock from the PLL.
#
# The PLL's reset is the reset net of eth_rx. LiteX's S7PLL puts eight
# registers clocked by its input in front of the PLL's RST, so the net
# ends in registers of eth_rx itself: no crossing.
#
# The PHY's reset pin is high from configuration on and is never pulsed,
# by no register and no timer (RST-002): LiteEth's
# reset after loading and its register ethphy_crg_reset are not built.

from migen import ClockDomain, Instance, Module, Signal
from litex.soc.cores.clock import S7PLL

from bitqan.phy.layouts import RGMII_CLK_FREQ


class RGMIIClocks(Module):
    """The port's two clock domains; the PHY's reset pin held high.

    Parameters:
        clock_pads:  the board's `eth_clocks` pads: `rx`, RXC.
        pads:        the board's `eth` pads: `rst_n`, the PHY's reset, where
                     the board has one (ARCH-129).
        speed_grade: the part's speed grade, for the PLL's ranges.

    Signals:
        cd_eth_rx (a clock domain, out): RXC on a global buffer; its `rst`
                  is driven by row 8's crossing.
        cd_eth_tx (a clock domain, out): the PLL's 125 MHz on a global
                  buffer; its `rst` is driven by row 9's crossing.
        locked (1, out, no clock): the PLL's LOCKED, low while eth_tx must
                  be in reset.

    No stream, no register. Clock domains: it makes eth_rx and eth_tx.
    """

    def __init__(self, clock_pads, pads, speed_grade):
        """Builds the clocks; the parameters are the class's."""
        self.clock_domains.cd_eth_rx = ClockDomain()
        self.clock_domains.cd_eth_tx = ClockDomain()
        self.locked = Signal()

        # The PHY's reset pin, where the board has one: a constant
        # (ARCH-129).
        if hasattr(pads, "rst_n"):
            self.comb += pads.rst_n.eq(1)

        # eth_rx: RXC through its input buffer onto a global buffer.
        rxc = Signal()
        self.specials += [
            Instance("IBUF", i_I=clock_pads.rx, o_O=rxc),
            Instance("BUFG", i_I=rxc, o_O=self.cd_eth_rx.clk),
        ]

        # eth_tx: the PLL on eth_rx, one output at phase 0, no reset of its
        # own; the PLL is reset with eth_rx.
        self.submodules.pll = pll = S7PLL(speedgrade=speed_grade)
        pll.register_clkin(self.cd_eth_rx.clk, RGMII_CLK_FREQ)
        pll.create_clkout(self.cd_eth_tx, RGMII_CLK_FREQ, phase=0, buf="bufg", with_reset=False)
        self.comb += [
            pll.reset.eq(self.cd_eth_rx.rst),
            self.locked.eq(pll.locked),
        ]
