#
# pin_groups.py: the pin groups of the chips the Zynq-7000 boards carry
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
# The pin groups of the chips every board of the design carries, the
# RTL8211F and the AD9361 with its 40 MHz reference: their timing is the
# chips', the same on every board, and their pins are named by the
# resources every board's platform declares (eth, eth_clocks, ad9361_rfic,
# ad9361_spi, clk40). The AD9361's data port is LVDS (ARCH-132): a pin is
# a pair, named by its P pin, whose N pin is the pair's (the platform's
# check). A board's PIN_GROUPS takes these, PIN_CHIPS, and adds its own:
# the pins it has beside them, and those it leaves unused.
#
# The data port's groups are timed at the period of the fastest DATA_CLK
# the build is timed for, its rfic_clock_max_hz (ARCH-029).
#
# The timed groups' delays outside the device, in ns:
# - rgmii_rx: the RTL8211F with its receive delay on holds data and RX_CTL
#   valid typically 2 ns before and after each edge of RXC (its data
#   sheet's table 60). Maximum: half the period less the setup; minimum:
#   the hold. The typical values.
# - rgmii_tx: data and TXC leave edge-aligned, the PHY adds the 2 ns to
#   TXC; RGMII allows 0.5 ns of skew (table 60): maximum half the period
#   less the skew, minimum the skew.
# - data_rx: the AD9361 changes its data and RX_FRAME 0.25 to 1.25 ns
#   after an edge of DATA_CLK (its data sheet, Rev. G, digital data
#   timing, LVDS), whose edges lie up to 0.2 ns from the middle at 4.000
#   ns; the I piece and RX_FRAME's change are sent on the rising edge and
#   taken on the falling one, the Q piece taken on the rising edge after
#   it (UG-570, figure 81), which is how Vivado pairs an input timed on
#   both edges. The maximum is 1.25 + 0.2 ns, the minimum the chip's 0.25
#   ns. zesdr tune places the window at run time, with the chip's delays
#   and the FPGA's (ARCH-086).
# - data_tx: the AD9361 asks for 1 ns of setup and 0 ns of hold against
#   FB_CLK; FB_CLK leaves through a serialiser, OSERDESE2, as the data do.

from bitqan.common.pin_timing import PinGroup
from bitqan.rfic.layouts import RFIC_CLOCK_MAX_HZ, rfic_period_ns

# The sources of the four timed groups' delays.
PIN_SOURCE_RGMII = "the RTL8211F's data sheet, table 60"
PIN_SOURCE_AD9361 = "the AD9361's data sheet, Rev. G, digital data timing (LVDS)"
PIN_SOURCE_AD9361_RX = PIN_SOURCE_AD9361 + "; the I piece and RX_FRAME sent on DATA_CLK's " \
    "rising edge, the Q piece on its falling edge (UG-570, figure 81), each taken on the edge " \
    "after it"

PIN_RGMII_RX = PinGroup("rgmii_rx", "input", clock="eth_clocks:rx", period=8.0,
                        pins=("eth:rx_ctl", "eth:rx_data"), edges="both", max=2.0, min=2.0,
                        source=PIN_SOURCE_RGMII)
PIN_RGMII_TX = PinGroup("rgmii_tx", "output", clock="eth_clocks:tx", period=8.0,
                        pins=("eth:tx_ctl", "eth:tx_data"), edges="both", max=3.5, min=0.5,
                        source=PIN_SOURCE_RGMII)
PIN_DATA_RX = PinGroup("data_rx", "input", clock="ad9361_rfic:rx_clk_p",
                       period=rfic_period_ns(RFIC_CLOCK_MAX_HZ),
                       pins=("ad9361_rfic:rx_frame_p", "ad9361_rfic:rx_data_p"), edges="both",
                       max=1.45, min=0.25, source=PIN_SOURCE_AD9361_RX)
PIN_DATA_TX = PinGroup("data_tx", "output", clock="ad9361_rfic:tx_clk_p",
                       period=rfic_period_ns(RFIC_CLOCK_MAX_HZ),
                       pins=("ad9361_rfic:tx_frame_p", "ad9361_rfic:tx_data_p"), edges="both",
                       max=1.0, min=0.0, source=PIN_SOURCE_AD9361, cell="OSERDESE2")
PIN_MDIO = PinGroup("mdio", "untimed", pins=("eth:mdc", "eth:mdio"),
                    why="a serial line of 2.5 MHz at most: MDC is made by the port's own "
                        "divider, MDIO is sampled inside through a BitCrossing")
PIN_RFIC_CONTROL = PinGroup(
    "rfic_control", "untimed",
    pins=tuple(f"ad9361_rfic:{s}" for s in ("rst_n", "enable", "txnrx", "en_agc", "sync",
                                             "ctrl", "stat")),
    why="levels the PS sets and reads: they pass no register of the fabric")
PIN_RFIC_SPI = PinGroup(
    "rfic_spi", "untimed", pins=tuple(f"ad9361_spi:{s}" for s in ("clk", "cs_n", "mosi", "miso")),
    why="the chip's SPI, from the PS: it passes no register of the fabric; the PS times its own "
        "SPI")
PIN_CLK40 = PinGroup("clk40", "reference", clock="clk40", period=25.0)

# The chips' groups, which every board's PIN_GROUPS begins with.
PIN_CHIPS = (PIN_RGMII_RX, PIN_RGMII_TX, PIN_MDIO, PIN_DATA_RX, PIN_DATA_TX, PIN_RFIC_CONTROL,
             PIN_RFIC_SPI, PIN_CLK40)
