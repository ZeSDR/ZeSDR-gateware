#
# poweron.py: the AD9361 held in reset from the PL's configuration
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
# The data port's PowerOnHold: the chip's reset when the PL starts (ARCH-095).
# The hold is a register whose initial value, 1, the configuration loads, and
# which no reset touches; a counter of sys, as free of resets, ends it after
# RFIC_POR_CLOCKS clocks, once. While it holds, ControlLines drives RESETB low
# and Mode holds the port's clock domain in reset, whatever the PS's line 0 and
# rfic_enable say. A later reset of sys starts nothing again: neither register
# has a reset.
#
# The AD9361 Reference Manual (UG-570) asks for RESETB low at least 1 us;
# the hold is twice that, the margin of ARCH-095.

from math import ceil

from migen import If, Module, Signal
from migen.fhdl.bitcontainer import bits_for

from bitqan.rfic.layouts import RFIC_NS_PER_S

# UG-570's minimum of RESETB low, in ns, and the hold's factor over it.
RFIC_RESETB_MIN_NS = 1000
RFIC_POR_MARGIN = 2


def rfic_por_clocks(sys_clk_freq):
    """RFIC_POR_CLOCKS: the hold's length in clocks of sys, twice the
    chip's minimum pulse (ARCH-095); 250 at 125 MHz.

    sys_clk_freq: sys's frequency in Hz.
    Returns the count."""
    return ceil(RFIC_POR_MARGIN * RFIC_RESETB_MIN_NS * int(sys_clk_freq) / RFIC_NS_PER_S)


class PowerOnHold(Module):
    """Hold the chip and the port's clock domain in reset for the first
    RFIC_POR_CLOCKS clocks of sys after the PL's configuration.

    Parameters:
        clocks: RFIC_POR_CLOCKS, from rfic_por_clocks.

    Signals, in sys:
        hold (1, out): a register, 1 from the configuration for `clocks`
            clocks, then 0 for good; no reset.

    No stream, no register of the bus. Clock domain: sys.
    """

    def __init__(self, clocks):
        """Builds the two registers; the parameter is the class's."""
        self.hold = Signal(reset=1, reset_less=True)

        # The clocks left after this one; its initial value is the
        # configuration's, as the hold's (ARCH-095).
        left = Signal(bits_for(clocks - 1), reset=clocks - 1, reset_less=True)

        # The hold ends in the clock after its last; the count stands then.
        self.sync += If(self.hold,
            If(left == 0,
                self.hold.eq(0),
            ).Else(
                left.eq(left - 1),
            ),
        )
