#
# banks.py: the bridge's register bus as LiteX's banks see it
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
# The top level's LiteXBanks: what LiteX's banks of registers see of the
# bridge's register bus, the request passed on and the read data left to
# System's OR with the blocks' CounterBanks (ARCH-050, ARCH-074). A module of
# one job in a file of its own (MOD-003).

from migen.fhdl.module import Module

from litex.soc.interconnect import csr_bus


class LiteXBanks(Module):
    """The bridge's register bus as LiteX's banks see it: the request
    passed on, the read data left to the system's OR.

    bridge: the bridge's csr_bus.Interface.

    view: the csr_bus.Interface LiteX's interconnect takes as its master.
    No register; clock domain: sys."""

    def __init__(self, bridge):
        """Builds the view; the parameter is the class's."""
        self.view = csr_bus.Interface.like(bridge)
        self.comb += [
            self.view.adr.eq(bridge.adr),
            self.view.we.eq(bridge.we),
            self.view.re.eq(bridge.re),
            self.view.dat_w.eq(bridge.dat_w),
        ]
