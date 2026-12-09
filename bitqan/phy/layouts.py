#
# layouts.py: the Ethernet port's own layouts and its one constant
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
# The layouts between the port's modules, declared once (IF-001). Plain data:
# importing it builds no logic and needs no simulator.
#
#   phy_bytes      the bytes: LiteEth's eth_phy_description(8), between the
#                  PHY's two modules and the core; never waits. `be` is
#                  tied to 1, `last` is with a frame's last byte
#   phy_words      the words: LiteEth's eth_phy_description(32), between
#                  the core and MAC
#   mdio_request   a frame PHYSetup asks MDIOMaster for; waits
#   mdio_reply     a frame of a request has ended; never waits
#   mdio_op        the word `op`, of the register mdio_op and of a request
#   setup          PHYSetup's record, in sys, to MDIOMaster
#   counts         EthernetCounters' record, in sys, to EyeScan
#
# A record is a layout of levels, each a register's output (ARCH-030).
# The bytes and the words are LiteEth's own layouts, used as they are,
# because the core asks for them.

from liteeth.common import eth_phy_description
from litex.soc.interconnect.stream import EndpointDescription

# RGMII's clock at 1000 Mbit/s: a fact of the standard, not of a board.
RGMII_CLK_FREQ = 125e6

# The widths: a byte, a word, an MDIO register's value, a count.
PHY_BYTE_BITS = 8
PHY_WORD_BITS = 32
MDIO_DATA_BITS = 16
PHY_COUNT_BITS = 32

# The bytes and the words.
phy_bytes = eth_phy_description(PHY_BYTE_BITS)
phy_words = eth_phy_description(PHY_WORD_BITS)

# mdio_op: the register (clause 22) or the device (clause 45), the PHY's
# address, the frame's opcode, and clause 45 (start bits 00), from bit 0
# up: 13 bits.
mdio_op = [
    ("reg", 5),
    ("phy", 5),
    ("opcode", 2),
    ("clause45", 1),
]
MDIO_OP_BITS = sum(width for _, width in mdio_op)

# mdio_request: `op`, and `data`, the value to write or a clause 45
# address. mdio_reply: `data`, the value read (for a write, not defined).
mdio_request = EndpointDescription([("op", MDIO_OP_BITS), ("data", MDIO_DATA_BITS)])
mdio_reply = EndpointDescription([("data", MDIO_DATA_BITS)])

# setup: the set-up has run, it restarted auto-negotiation, the PHY did not
# answer, and the EEE advertisement it found.
setup = [
    ("done", 1),
    ("restarted", 1),
    ("no_phy", 1),
    ("eee_adv", MDIO_DATA_BITS),
]

# counts: frames from the PHY, good frames, bad frames, for the eye scan.
counts = [
    ("frames", PHY_COUNT_BITS),
    ("good", PHY_COUNT_BITS),
    ("bad", PHY_COUNT_BITS),
]


def mdio_op_word(reg, phy, opcode):
    """The word `op` of a clause 22 frame, as the set-up master writes it,
    by the layout mdio_op.

    reg:    the register, 5 bits.
    phy:    the PHY's address, 5 bits.
    opcode: the frame's opcode, 2 bits.
    Returns the 13-bit word as an int, `clause45` 0; raises ValueError for
    a field that does not fit."""
    values = {"reg": reg, "phy": phy, "opcode": opcode, "clause45": 0}
    word, offset = 0, 0
    for name, width in mdio_op:
        if not 0 <= values[name] < 1 << width:
            raise ValueError(f"{name} {values[name]} does not fit {width} bits")
        word |= values[name] << offset
        offset += width
    return word
