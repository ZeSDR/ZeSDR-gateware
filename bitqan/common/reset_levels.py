#
# reset_levels.py: ResetLevels, each domain's reset of a pair as a level in
#   the other domain, crossed once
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
# The library's ResetLevels: the one place where each domain's reset of a
# pair crosses into the other domain, as a level, through a BitCrossing of the
# reset net. Every StreamCrossing of the pair takes these two copies (CDC-004,
# ARCH-084). It is no sixth kind of crossing: its rows are its two
# BitCrossings'.

from migen import Module, ResetSignal

from bitqan.common.bit_crossing import BitCrossing


class ResetLevels(Module):
    """Each domain's reset of a pair, crossed into the other domain once.

    Parameters:
        cd_a, cd_b: the two domains' final names.

    Signals:
        level[cd] (1, out, cd), for cd of the two: the other domain's
            reset as a level in cd, two clocks of cd behind the reset net;
            0 from power-up until the first crossing.

    No stream, no register. Clock domains: cd_a and cd_b. Its rows of the
    crossings' list are its two BitCrossings', `into_<cd>`, each from the
    other domain's reset net.
    """

    def __init__(self, cd_a, cd_b):
        """Builds the two crossings; the parameters are the class's."""
        if cd_a == cd_b:
            raise ValueError(f"a pair of {cd_a!r} with itself")
        self.pair = frozenset((cd_a, cd_b))
        self.level = {}

        # Each reset net into the other domain, with no source register:
        # it is asserted without its clock (BitCrossing's reset net).
        for cd_to, cd_from in ((cd_a, cd_b), (cd_b, cd_a)):
            crossing = BitCrossing(cd_from, cd_to, i=ResetSignal(cd_from))
            setattr(self.submodules, f"into_{cd_to}", crossing)
            self.level[cd_to] = crossing.o
