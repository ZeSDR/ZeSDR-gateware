#
# plutosky_r2.py: LiteX platform (part, pins, pin groups, PS settings,
# facts) of the OpenSourceSDRLab PlutoSky R2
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
# LiteX platform for the OpenSourceSDRLab PlutoSky R2 (XC7Z020-2CLG484I +
# AD9361 + RTL8211F), as plain data: the part and its grade, every pin
# with its I/O standard, the PS's settings, the pin groups, and the
# board's facts that reach the blocks through the board's interface
# (ARCH-080). It holds no logic: the family's platform does what is done
# with them.
#
# Pin assignments are read from the board's schematic
# (hardware/PlutoSky-R2_Schematic.pdf in
# https://github.com/OpenSourceSDRLab/PlutoSky-R2, commit 6b42667, sheet
# 4); the AD9361's are as the vendor's pin definitions declare them, the
# board repository's constraints for the AD9361
# (vivado/AD936X/AD936X_PL/projects/fmcomms2/zc702/.../system_constr.xdc),
# which are taken as correct (ARCH-128). The AD9361's data port is LVDS
# (ARCH-132): its 16 pairs are all in bank 13, its control and SPI lines
# in banks 13 and 34, their standards the family's (chip_pins.py); the
# Ethernet's pins in bank 35 at 1.8 V, the reference and the ADF4001 in
# bank 33 at 3.3 V. A pair is given by its two balls, P then N.

from litex.build.generic_platform import IOStandard, Misc, Pins, Subsignal

from bitqan.common.pin_timing import PinGroup
from arch.zynq7000.chip_pins import ad9361_rfic, ad9361_spi
from arch.zynq7000.pin_groups import PIN_CHIPS
from arch.zynq7000.platform import Platform as Zynq7000Platform

# IOs -------------------------------------------------------------------------

_io = [
    # Clk: the 40 MHz reference, shared with the AD9361 (CLK_40M_FPGA).
    # Bank 33, 3.3 V.
    ("clk40", 0, Pins("Y19"), IOStandard("LVCMOS33")),

    # The ADF4001 that locks the reference to 10 MHz (SPI, write-only, and
    # its lock). Bank 33, 3.3 V. Not used (ARCH-128).
    ("adf4001", 0,
        Subsignal("le",   Pins("AB22")),
        Subsignal("mosi", Pins("AA21")),
        Subsignal("sclk", Pins("AB21")),
        Subsignal("lock", Pins("AA22")),
        IOStandard("LVCMOS33"),
    ),

    # RGMII Ethernet (RTL8211F, MDIO address 1, both delays on by its
    # straps). Bank 35, 1.8 V. Its reset is pulled up on the board and has
    # no pin (ARCH-129).
    ("eth_clocks", 0,
        Subsignal("tx", Pins("D18"), Misc("SLEW=FAST")),
        Subsignal("rx", Pins("B19")),
        IOStandard("LVCMOS18"),
    ),
    ("eth", 0,
        Subsignal("mdio",    Pins("B15")),
        Subsignal("mdc",     Pins("C15")),
        Subsignal("rx_ctl",  Pins("C18")),
        Subsignal("rx_data", Pins("A21 A19 A18 A22")),
        Subsignal("tx_ctl",  Pins("C17"),             Misc("SLEW=FAST")),
        Subsignal("tx_data", Pins("A17 B17 A16 B16"), Misc("SLEW=FAST")),
        IOStandard("LVCMOS18"),
    ),

    # AD9361 SPI.
    ad9361_spi(clk="U12", cs_n="V10", mosi="U10", miso="U9"),

    # AD9361 data port, LVDS (ARCH-128): the chip's P1 receives on the
    # pairs named for receiving, its P0 sends on those for sending. Bank
    # 13; the control lines in banks 13 and 34. The board has no transmit
    # amplifier, and no pin for one (ARCH-129).
    ad9361_rfic(
        rx_clk="AA7 AA6", rx_frame="AA9 AA8",
        rx_data=["AB10 AB9", "Y11 Y10", "AA11 AB11", "V12 W12", "AA12 AB12", "W11 W10"],
        tx_clk="Y6 Y5", tx_frame="Y9 Y8",
        tx_data=["Y4 AA4", "AB2 AB1", "W6 W5", "V5 V4", "T4 U4", "AB5 AB4"],
        rst_n="U11", enable="W8", txnrx="R16", en_agc="T18", sync="R15",
        ctrl="R7 V7 W7 V9",                 # CTRL_IN0-3.
        stat="U6 T6 AB6 U7 AB7 U5 R6 P16",  # CTRL_OUT0-7.
    ),
]

# The PS's settings that are the board's (ps7.py adds the design's): its
# banks' voltages, its package, its peripherals on MIO and its DDR, as the
# board's factory firmware sets them: the PlutoSDR firmware v0.38 as the
# board repository ports it (firmware/source/, its patch of
# hdl/projects/pluto/system_bd.tcl). Its DDR has the three trainings on,
# write levelling, read DQS gate and read data eye, and the PlutoSDR's
# delays for lanes 0 and 1, Vivado's defaults for lanes 2 and 3, written
# out here; the loader in the board's factory flash writes the registers
# these give, every one. The DDR is two Micron MT41K256M16
# (DDR3L, 4 Gb x16) on 32 bits, 1 GiB.

PS7_CONFIG = {
    "PCW_PRESET_BANK0_VOLTAGE"           : "LVCMOS 3.3V",
    "PCW_PRESET_BANK1_VOLTAGE"           : "LVCMOS 3.3V",
    "PCW_PACKAGE_NAME"                   : "clg484",
    "PCW_SD0_PERIPHERAL_ENABLE"          : 1,
    "PCW_SD0_SD0_IO"                     : "MIO 40 .. 45",
    "PCW_SDIO_PERIPHERAL_FREQMHZ"        : 50,
    "PCW_UART1_PERIPHERAL_ENABLE"        : 1,
    "PCW_UART1_UART1_IO"                 : "MIO 8 .. 9",
    "PCW_I2C0_PERIPHERAL_ENABLE"         : 0,
    "PCW_I2C1_PERIPHERAL_ENABLE"         : 0,
    "PCW_QSPI_PERIPHERAL_ENABLE"         : 1,
    "PCW_QSPI_GRP_SINGLE_SS_ENABLE"      : 1,
    "PCW_UIPARAM_DDR_PARTNO"             : "MT41K256M16 RE-125",
    "PCW_UIPARAM_DDR_MEMORY_TYPE"        : "DDR 3 (Low Voltage)",
    "PCW_UIPARAM_DDR_BUS_WIDTH"          : "32 Bit",
    "PCW_UIPARAM_DDR_USE_INTERNAL_VREF"  : 0,
    "PCW_UIPARAM_DDR_TRAIN_WRITE_LEVEL"  : 1,
    "PCW_UIPARAM_DDR_TRAIN_READ_GATE"    : 1,
    "PCW_UIPARAM_DDR_TRAIN_DATA_EYE"     : 1,
    "PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_0" : 0.048,
    "PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_1" : 0.050,
    "PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_2" : 0.0,
    "PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_3" : 0.0,
    "PCW_UIPARAM_DDR_BOARD_DELAY0"       : 0.241,
    "PCW_UIPARAM_DDR_BOARD_DELAY1"       : 0.240,
    "PCW_UIPARAM_DDR_BOARD_DELAY2"       : 0.25,
    "PCW_UIPARAM_DDR_BOARD_DELAY3"       : 0.25,
}

# Pin groups ------------------------------------------------------------------
#
# The chips' groups (pin_groups.py of the family), and the R2's own: the
# pins nothing uses. It has no rfic_static, as it has no amplifier.

PIN_GROUPS = PIN_CHIPS + (
    PinGroup("unused", "unused",
             pins=("adf4001:le", "adf4001:mosi", "adf4001:sclk", "adf4001:lock"),
             why="the reference's PLL: nothing drives or reads it (ARCH-128)"),
)


# Platform --------------------------------------------------------------------

class Platform(Zynq7000Platform):
    """The PlutoSky R2: its part, its pins, its pin groups and its facts,
    as the family's platform takes them (arch/zynq7000/platform.py)."""

    # The part and its speed grade -2: the XC7Z020-2CLG484I, as the board's
    # schematic names it, its I the industrial temperature range, timed with
    # the -2's speed data (ARCH-060).
    PART = "xc7z020clg484"
    SPEED_GRADE = -2

    # The fabric's pins, the PS's DDR (32-bit DDR3L, two MT41K256M16: four
    # byte lanes, 15 row address bits) and settings, the pin groups.
    IO = _io
    PS_DDR_BYTES = 4
    PS_DDR_ADDRESS_BITS = 15
    PS7_CONFIG = PS7_CONFIG
    PIN_GROUPS = PIN_GROUPS

    # The reference, a whole number of Hz.
    CLK40_FREQ = 40_000_000

    # The delay groups of the two banks with input delays (ARCH-032):
    # bank 35 holds the RGMII receive pins, bank 13 the data port's.
    ETH_DELAY_GROUP = "delays_bank35"
    RFIC_DELAY_GROUP = "delays_bank13"

    # The Ethernet PHY: its address, its set-up delay in seconds, and the
    # receive tap.
    PHY_ADDRESS = 1
    PHY_SETUP_DELAY = 100e-3
    RX_TAP = 30

    # The IQ stream's ring: the top 64 MiB of the board's 1 GiB, which
    # Linux's device tree keeps free.
    RING_BASE = 0x3c00_0000
    RING_SIZE = 0x0400_0000

    # The board's name, which the identifier carries; the build's name, the
    # prefix of its files.
    BOARD_NAME = "PlutoSky R2"
    NAME = "plutosky_r2_platform"
