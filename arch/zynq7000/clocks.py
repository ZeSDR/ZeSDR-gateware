#
# clocks.py: a Zynq-7000 board's clocks: sys and idelay from the 40 MHz
# reference, reset with the PS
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
# The top level's Clocks: LiteX's S7PLL on the 40 MHz reference, twice the
# library's clock domain: sys at 125 MHz with its reset on a global buffer,
# idelay at 200 MHz with its reset on ordinary routing. The PLL is reset by the
# PS's reset output and by nothing else (ARCH-005): the module has no member
# `rst`, so that LiteX finds nothing to connect a reset request to.
#
# LiteX's PLL class puts eight registers in the reference's clock between
# its reset input and the PLL's RST (row 40 of the crossings); with the
# PLL's two reset synchronisers (rows 14 and 15) they are upstream's
# crossings, handed over as rows of the list. The PS's reset output has no
# clock and no constraint.

from migen import ClockDomain, Module

from litex.soc.cores.clock import S7PLL

from bitqan.common.crossing_list import CrossingRow
from bitqan.common.sys_clock import SYS_CLK_FREQ

# The reference's name in the crossings' list and in the build's clocks: it
# is no domain of the design, and is named by its pin.
CLOCKS_REFERENCE = "clk40"

# The upstream class whose crossings the module hands over.
CLOCKS_UPSTREAM = "S7PLL"


class Clocks(Module):
    """The PLL and the domains sys and idelay, reset with the PS.

    Parameters:
        platform:   the board's Platform: the pin clk40, SPEED_GRADE,
                    CLK40_FREQ and DELAY_CLK_FREQ.
        ps_reset_n: the PS's FCLK_RESET0_N, as LiteX's PS class drives it:
                    low holds the PLL in reset. No clock.

    Clock domains made: sys (the library's SYS_CLK_FREQ, its reset over a
    global buffer) and idelay (DELAY_CLK_FREQ, its reset on ordinary
    routing). Both resets are asserted while the PLL is not locked and
    released on the domain's second clock after the lock. No stream, no register.

    upstream_crossings: rows 14, 15 and 40 of the crossings, LiteX's.
    """

    def __init__(self, platform, ps_reset_n):
        """Builds the clocks; the parameters are the class's."""
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.clock_domains.cd_idelay = ClockDomain("idelay")

        # The PLL on the reference, no buffer of ours in the clock's path
        # (TIME-003): Vivado puts the input buffer and the global buffer
        # in front of it. Its reset is the PS's, inverted, at the input of
        # LiteX's chain of eight stages (ARCH-005).
        self.submodules.pll = pll = S7PLL(speedgrade=platform.SPEED_GRADE)
        self.comb += pll.reset.eq(~ps_reset_n)
        pll.register_clkin(platform.request("clk40"), platform.CLK40_FREQ)

        # The two domains: sys's reset reaches its loads over a global
        # buffer (RST-001), idelay's over ordinary routing (ARCH-093).
        pll.create_clkout(self.cd_sys, SYS_CLK_FREQ, reset_buf="bufg")
        pll.create_clkout(self.cd_idelay, platform.DELAY_CLK_FREQ)

        # Rows 14, 15 and 40 of the crossings, upstream's (ARCH-080).
        self.upstream_crossings = [
            CrossingRow("reset", None, "sys", 1, "pll", CLOCKS_UPSTREAM),
            CrossingRow("reset", None, "idelay", 1, "pll", CLOCKS_UPSTREAM),
            CrossingRow("reset", None, CLOCKS_REFERENCE, 1, "pll", CLOCKS_UPSTREAM),
        ]
