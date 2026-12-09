#
# places.py: the register space and every block's place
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
# The top level's places, as plain data that the gateware and the tests import;
# neither Migen nor LiteX. A register block's base is REGISTER_BASE plus
# REGISTER_PAGE_SIZE times its place (REQ-DEV-004, SCOPE-003). The class says
# who may open a block: `user`, user space, by a node of the device tree;
# `driver`, a driver, by its own node with the block's interrupt; `none`,
# neither (the JTAG tool, the tests). A block that user space may not open
# shares no 4 KiB page with one it may (ARCH-051): gem and net_test are each
# alone on a page.

# The register space: 64 places of 512 words, one to one behind GP0.
REGISTER_BASE = 0x4000_0000
REGISTER_PAGE_SIZE = 0x800
REGISTER_ADDRESS_BITS = 15
REGISTER_PLACE_WORDS = 512

# An access that nothing answers ends after this many clocks of sys
# (ARCH-050).
BUS_TIMEOUT = 256

# The classes of a block, and the shared interrupt of the block of the
# class `driver`: IRQ_F2P[0], the GIC's shared interrupt 29.
REGISTER_USER = "user"
REGISTER_DRIVER = "driver"
REGISTER_NONE = "none"
REGISTER_DRIVER_IRQ = 29

# The design block that owns the top level's own register blocks.
REGISTER_TOP_LEVEL = "top_level"

# Every register block: its place, the design block that owns it (its
# attribute in System), its class. The places follow each other
# (SCOPE-003): the blocks user space may open from place 2, then the
# others, each page of two places holding blocks of one kind (ARCH-051).
# Place 9 is the second half of dmx's page, and place 15 of net_test's,
# which is alone on its page; gem, alone on its own, is the last.
REGISTER_PLACES = {
    "ctrl":            (0, REGISTER_TOP_LEVEL, REGISTER_NONE),
    "identifier_mem":  (1, REGISTER_TOP_LEVEL, REGISTER_NONE),
    "feature":         (2, REGISTER_TOP_LEVEL, REGISTER_USER),
    "net":             (3, "shared_path", REGISTER_USER),
    "slot":            (4, "udp_slots", REGISTER_USER),
    "rfic":            (5, "data_port", REGISTER_USER),
    "iq":              (6, "iq_stream", REGISTER_USER),
    "spectrum_engine": (7, "spectrum_engine", REGISTER_USER),
    "dmx":             (8, "downmixers", REGISTER_USER),
    "mdio":            (10, "ethernet_port", REGISTER_NONE),
    "rgmii_rx_eye":    (11, "ethernet_port", REGISTER_NONE),
    "eth_counters":    (12, "ethernet_port", REGISTER_NONE),
    "ethmac":          (13, "ethernet_port", REGISTER_NONE),
    "net_test":        (14, "udp_slots", REGISTER_NONE),
    "gem":             (16, "linux_mac", REGISTER_DRIVER),
}


def place_base(name):
    """A register block's base address on the bus.

    name: the register block's name. Returns the address."""
    return REGISTER_BASE + REGISTER_PAGE_SIZE * REGISTER_PLACES[name][0]


def export_classes(missing=()):
    """The class column for the register export, for the register blocks
    built: {block: (class, the shared interrupt of a driver's block, or
    None)}.

    missing: the register blocks a build without features leaves out
             (features.missing_register_blocks())."""
    return {name: (cls, REGISTER_DRIVER_IRQ if cls == REGISTER_DRIVER else None)
            for name, (_, _, cls) in REGISTER_PLACES.items() if name not in missing}
