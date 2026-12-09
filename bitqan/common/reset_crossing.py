#
# reset_crossing.py: ResetCrossing, a clock domain's reset, asserted at once
#   and released with the domain's clock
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
# The library's ResetCrossing: a shell over Migen's AsyncResetSynchronizer
# that names the source's domain, puts the reset on a global buffer (RST-001),
# and carries its row of the crossings' list. A domain whose reset reaches a
# handful of loads over ordinary routing (ARCH-093) takes no ResetCrossing.
#
# LiteX's Xilinx lowering builds the two stages from FDPE and puts a BUFG
# behind them when the domain has the attribute `rst_buf`; it is the
# attribute LiteX's own clock generators set. An active-low reset reaches
# the stages through an inversion, which the lowering makes a signal of
# its own: a LUT of one input in front of both stages, as in front of
# LiteX's S7PLL's reset synchronisers (ARCH-085).

from migen import Module, Signal
from migen.genlib.resetsync import AsyncResetSynchronizer

from bitqan.common.crossing_list import CrossingRow

# The buffer LiteX's lowering puts behind the stages, by the attribute it
# reads.
RESET_GLOBAL_BUFFER = "bufg"


class ResetCrossing(Module):
    """A domain's reset, made from a signal of another domain or of none:
    asserted at once, without a clock, and released on the second edge of
    the domain's own clock after `reset` falls.

    Parameters:
        cd:            the ClockDomain that is reset.
        cd_from:       the domain `reset` comes from; None for a source
                       without a clock (a pin, a PLL's `locked`).
        active_low:    `reset` is low while the domain must be in reset (a
                       PLL's `locked`).

    Signals:
        reset (1, in, cd_from): a register's output or a primitive's pin.
        cd.rst (1, out, cd): the domain's reset.

    No stream, no register. Clock domain: cd. `crossing` is its row of the
    list.
    """

    def __init__(self, cd, cd_from, active_low=False):
        """Builds the crossing; the parameters are the class's."""
        self.reset = Signal()
        self.crossing = CrossingRow("reset", cd_from, cd.name, 1)

        # The global buffer behind the stages (RST-001).
        cd.rst_buf = RESET_GLOBAL_BUFFER

        # Upstream's two stages with their asynchronous preset.
        self.specials += AsyncResetSynchronizer(cd, ~self.reset if active_low else self.reset)
