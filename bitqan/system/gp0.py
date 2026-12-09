#
# gp0.py: GP0's bridge: the PS's register port as a registered Wishbone master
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
# The top level's GP0Bridge: the library's AXIWishboneBridge on the PS's port
# and a WishboneStage behind it. The bridge drives every signal of the port
# from a register, so that it alone is the registered boundary at the PS7's
# hard port (IF-002, ARCH-050); it takes a burst apart into single accesses.
# The WishboneStage keeps the bus's arbiter and decoder and the bridge's answer
# logic apart (REG-002, ARCH-050). Addresses pass unchanged: a bus address is
# the PS's (REQ-DEV-004).

from migen import Module

from litex.soc.interconnect import wishbone

from bitqan.common.axi_wishbone_bridge import AXIWishboneBridge
from bitqan.common.wishbone_stage import WishboneStage


class GP0Bridge(Module):
    """The PS's GP0 as a Wishbone master of the register bus.

    Parameters:
        axi: the port, LiteX's AXIInterface as its PS class gives it: AXI3,
             32-bit data and addresses, 12-bit IDs; aw, w, b, ar and r are
             streams. The PS may hold b and r; the bridge may hold aw, w
             and ar.

    Interfaces:
        bus: Wishbone, 32-bit data, word addresses, classic cycles: one
             access at a time, each held until answered.

    Every channel's valid, payload and ready towards the PS is a
    register's output, the bridge's, and so are the request and the
    answer towards the bus. A single read takes 5 clocks of sys from its address taken at the
    port to its word offered to the PS, with a bus that answers in the
    clock after the request. Clock domain: sys. No register of the bus's
    own.
    """

    def __init__(self, axi):
        """Builds the bridge; the parameter is the class's."""
        self.bus = wishbone.Interface(data_width=32, address_width=32, addressing="word")

        # IF-002: the library's bridge on the port itself, every signal it
        # drives a register's output; a burst as single accesses,
        # addresses unchanged.
        bridged_bus = wishbone.Interface(data_width=32, address_width=32, addressing="word")
        self.submodules.bridge = AXIWishboneBridge(axi, bridged_bus)

        # REG-002: the request and the answer through registers.
        self.submodules.stage = WishboneStage(bridged_bus, self.bus)
