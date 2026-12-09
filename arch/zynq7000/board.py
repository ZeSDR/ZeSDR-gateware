#
# board.py: a Zynq-7000 board: its clocks, its delay references, its PS,
# its interface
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
# The top level's Board: made by the system as its submodule `board`, given the
# Platform. It makes the PS, Clocks and a delay reference for each I/O bank
# with input delays (ARCH-032), holds the board's two crossings, each
# reference's `ready` into sys beside it (rows 16 and 41, CDC-004), and fills
# the board's one interface. No logic: connections and two crossing components.
# There is no board without its PS.

from migen import ClockDomainsRenamer, Module, Record

from bitqan.common.bit_crossing import BitCrossing
from bitqan.common.delay_reference import DelayReference
from bitqan.rfic.layouts import ps_lines
from bitqan.system.interface import BoardInterface
from arch.zynq7000.clocks import Clocks
from arch.zynq7000.ps7 import PS

# The domain of the delay references.
BOARD_DELAY_DOMAIN = "idelay"

# The pads the board hands the blocks: those every board has, and those a
# board may lack, which are handed over as None where it does (ARCH-129).
# The PHY's reset is a subsignal of eth, which a board may lack as well.
BOARD_PADS = ("eth_clocks", "eth", "ad9361_rfic")
BOARD_PADS_OPTIONAL = ("tx_amp_en",)


class Board(Module):
    """A Zynq-7000 board's clocks, delay references and PS, and its
    interface.

    Parameters:
        platform: the board's Platform.

    interface: the BoardInterface the system reads. Clock domains: sys and
    idelay, Clocks'. The two crossings: a BitCrossing from no clock into
    sys per delay reference. No stream, no register.
    """

    def __init__(self, platform):
        """Builds the board; the parameter is the class's."""
        # The PS, then the clocks it resets.
        lines = Record(ps_lines)
        self.submodules.ps = PS(platform, platform.request("ad9361_spi"), lines)
        self.submodules.clocks = Clocks(platform, self.ps.reset_n)

        # A delay reference per bank, in its bank's delay group, its ready
        # crossed once beside it (rows 16 and 41).
        references = {}
        for name, group in (("eth", platform.ETH_DELAY_GROUP),
                            ("rfic", platform.RFIC_DELAY_GROUP)):
            reference = ClockDomainsRenamer(BOARD_DELAY_DOMAIN)(DelayReference(group))
            setattr(self.submodules, f"{name}_reference", reference)
            ready = BitCrossing(None, "sys", i=reference.ready)
            setattr(self.submodules, f"{name}_ready", ready)
            references[name] = ready.o

        # The board's one interface: its ports, its facts unread.
        self.interface = BoardInterface(
            platform=platform, speed_grade=platform.SPEED_GRADE, delay_clk_freq=platform.DELAY_CLK_FREQ,
            eth_delay_group=platform.ETH_DELAY_GROUP, rfic_delay_group=platform.RFIC_DELAY_GROUP,
            eth_delay_ready=references["eth"], rfic_delay_ready=references["rfic"],
            phy_address=platform.PHY_ADDRESS, setup_delay=platform.PHY_SETUP_DELAY,
            rx_tap=platform.RX_TAP,
            gp0=self.ps.gp0, hp=self.ps.hp, irq=self.ps.irq, ps_lines=lines,
            gpio_lines=self.ps.gpio_lines,
            pads={**{name: platform.request(name) for name in BOARD_PADS},
                  **{name: platform.request(name, loose=True) for name in BOARD_PADS_OPTIONAL}},
            ring_base=platform.RING_BASE, ring_size=platform.RING_SIZE,
            pin_groups=platform.pin_groups)
