#
# pulse_crossing.py: PulseCrossing, an event of one clock into another
#   domain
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
# The library's PulseCrossing: a shell over Migen's PulseSynchronizer, which
# already names both domains and registers its source in a toggle; the shell
# adds its row of the crossings' list (CDC-003) and nothing else.

from migen import Module
from migen.genlib.cdc import PulseSynchronizer

from bitqan.common.crossing_list import CrossingRow


class PulseCrossing(Module):
    """An event of one clock in one domain as an event of one clock in
    another. Pulses closer than two destination periods and one source
    period are lost in pairs.

    Parameters:
        cd_from: the domain of `i`.
        cd_to:   the domain of `o`.

    Signals:
        i (1, in, cd_from): each clock it is high is one event.
        o (1, out, cd_to):  high for one clock per event that arrived.

    No stream, no register. Clock domains: cd_from (the toggle) and cd_to
    (its two stages and the edge detection). `crossing` is its row of the
    list.
    """

    def __init__(self, cd_from, cd_to):
        """Builds the crossing; the parameters are the class's."""
        self.crossing = CrossingRow("pulse", cd_from, cd_to, 1)

        # Upstream's toggle, its two stages and the exclusive-or of the
        # second stage with its value of the clock before; no reset in any
        # of them, so a reset of either domain makes no event.
        self.submodules.pulse = PulseSynchronizer(cd_from, cd_to)
        self.i = self.pulse.i
        self.o = self.pulse.o
