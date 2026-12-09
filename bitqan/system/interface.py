#
# interface.py: the board's one interface: what a board gives the system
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
# The top level's BoardInterface, once and for no board: a plain record, no
# logic. The system reads its ports and passes the facts on unread (ARCH-080).
# The clocks and resets are not members: the domains sys and idelay are the
# board's, which is in the design, and are found by their names.

from collections import namedtuple
from dataclasses import dataclass

# The PS's GPIO controller as Linux sees it, for the device tree's line
# names (ARCH-113): its label in Linux's device tree, and its lines' names
# by Linux's number, "" for a line without one.
GpioLines = namedtuple("GpioLines", "label names")


@dataclass
class BoardInterface:
    """What a board gives the system.

    platform:         LiteX's platform: the pads' source, the toolchain.
    speed_grade:      the part's speed grade, for a block's own PLL.
    delay_clk_freq:   the delay references' frequency, in Hz.
    eth_delay_group:  the delay group of the Ethernet port's bank.
    rfic_delay_group: the delay group of the data port's bank.
    eth_delay_ready:  1 bit in sys: that bank's reference is ready (row 16).
    rfic_delay_ready: 1 bit in sys: that bank's reference is ready (row 41).
    phy_address:      the Ethernet PHY's MDIO address.
    setup_delay:      the PHY's set-up delay, in seconds.
    rx_tap:           the built receive tap of the RGMII pins.
    gp0:              the register bus's master port, LiteX's AXIInterface.
    hp:               the three memory ports, HP0, HP1, HP2.
    irq:              the processor's 16 interrupt inputs, a Signal.
    ps_lines:         the PS's lines, the Record bitqan/rfic declares.
    gpio_lines:       the PS's GPIO controller's lines by name, GpioLines,
                      as the board wires them, for the register export.
    pads:             {name: record of pads}: eth_clocks, eth, ad9361_rfic,
                      tx_amp_en; None for a pad the board lacks
                      (ARCH-129).
    ring_base:        the memory kept for the IQ stream's ring: its place.
    ring_size:        and its size, in bytes.
    pin_groups:       the board's pin groups.
    """
    platform: object
    speed_grade: int
    delay_clk_freq: float
    eth_delay_group: str
    rfic_delay_group: str
    eth_delay_ready: object
    rfic_delay_ready: object
    phy_address: int
    setup_delay: float
    rx_tap: int
    gp0: object
    hp: tuple
    irq: object
    ps_lines: object
    gpio_lines: GpioLines
    pads: dict
    ring_base: int
    ring_size: int
    pin_groups: tuple
