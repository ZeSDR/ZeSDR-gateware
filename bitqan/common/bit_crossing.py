#
# bit_crossing.py: BitCrossing, a level from one clock domain into another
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
# The library's BitCrossing: a shell over Migen's MultiReg that names both
# domains (CDC-002), registers its input in the source domain so that no logic
# sits in front of the synchroniser, and carries its row of the crossings' list
# (CDC-003).
#
# A domain's reset net crosses without a source register, as it is asserted
# without its clock: the shell is given that domain as `cd_from` and the
# net as `i`, and its row names the domain as `from`, as the build's report
# does.
#
# One choice beside the shells' interface: the signal to cross may be
# given as `i`. With a source domain the shell otherwise makes it; without
# one (`cd_from` None), and for a reset net, it must be given, so that the
# shell can refuse anything else at its construction.

from migen import Module, ResetSignal, Signal
from migen.genlib.cdc import MultiReg

from bitqan.common.crossing_list import CrossingRow


class BitCrossing(Module):
    """One or more independent bits, each a level, into another domain.

    Parameters:
        cd_from: the domain `i` belongs to; None for a level that has no
                 clock (a pin's buffer, a primitive's output, a GPIO of
                 the PS).
        cd_to:   the domain `o` belongs to.
        i:       the signal to cross, one bit by default; several cross
                 each by itself. With `cd_from` None it is required
                 and a Signal, nothing computed; `cd_from`'s reset net,
                 ResetSignal(cd_from), crosses with no source register.

    Signals:
        i (in, cd_from), o (out, cd_to), as wide as `i`: o is 0 from
        power-up until the first crossing.

    No stream, no register. Clock domains: cd_from (the source register)
    and cd_to (the two stages). `crossing` is its row of the list.
    """

    def __init__(self, cd_from, cd_to, i=None):
        """Builds the crossing; the parameters are the class's."""
        # Without a source clock only a plain signal may cross, and a reset
        # net only from its own domain: no logic in front of the
        # synchroniser (CDC-002).
        reset_net = isinstance(i, ResetSignal)
        if cd_from is None and not isinstance(i, Signal):
            raise ValueError("a bit without a source domain must be a plain signal")
        if reset_net and i.cd != cd_from:
            raise ValueError(f"the reset net of {i.cd!r} crosses from {i.cd!r}")
        self.i = Signal() if i is None else i
        self.o = Signal(len(self.i))
        self.crossing = CrossingRow("bit", cd_from, cd_to, len(self.o))

        # The source register ends every path from the source's logic; it
        # has no reset, as the stages have none. A reset net has none.
        source = self.i
        if cd_from is not None and not reset_net:
            source = Signal(len(self.i), reset_less=True)
            sync_from = getattr(self.sync, cd_from)
            sync_from += source.eq(self.i)

        # Migen's two stages in the destination: ASYNC_REG and the false
        # path into the first stage come with LiteX's Xilinx lowering.
        self.specials += MultiReg(source, self.o, odomain=cd_to)
