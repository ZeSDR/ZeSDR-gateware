#
# antsdr_e200.py: LiteX platform (part, pins, pin groups, facts) of the
# MicroPhase AntSDR E200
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
# LiteX platform for the MicroPhase AntSDR E200 (Zynq-7020 + AD9361 +
# RTL8211F), as plain data: the part and its grade, every pin with its I/O
# standard, the PS's settings, the pin groups, and the board's facts that
# reach the blocks through the board's interface (ARCH-080). It holds no
# logic: the family's platform does what is done with them.
#
# Pin assignments are taken from MicroPhase's UHD firmware for this board:
#   https://github.com/MicroPhase/antsdr_uhd
#   firmware/fpga/antsdr_e200/xdc/e200.xdc
# and the AD9361's data port is wired as LVDS pairs as the board's
# schematic routes them (sheets 5 and 11, ARCH-128). PL IOs sit in the 1.8V
# banks 34/35, except the trim DAC and PPS input in bank 13, which runs at
# 3.3V (schematic sheet 4; MicroPhase's ADI-based firmware also uses
# LVCMOS33 there). Bank 34 holds the AD9361's pins alone, their standards
# the family's (chip_pins.py, ARCH-128); three of its status lines are in
# bank 35, LVCMOS18 (PIN_STANDARDS). A pair is given by its two balls, P
# then N.

from litex.build.generic_platform import IOStandard, Misc, Pins, Subsignal

from bitqan.common.pin_timing import PinGroup
from arch.zynq7000.chip_pins import ad9361_rfic, ad9361_spi
from arch.zynq7000.pin_groups import PIN_CHIPS
from arch.zynq7000.platform import Platform as Zynq7000Platform

# IOs -------------------------------------------------------------------------

_io = [
    # Clk: 40MHz VCTCXO, shared with the AD9361 reference input.
    ("clk40", 0, Pins("K17"), IOStandard("LVCMOS18")),

    # VCTCXO trim DAC (SPI, write-only). Bank 13, 3.3V.
    ("vctcxo_dac", 0,
        Subsignal("sync_n", Pins("V6")),
        Subsignal("sclk",   Pins("W6")),
        Subsignal("din",    Pins("V10")),
        IOStandard("LVCMOS33"),
    ),

    # External references.
    ("pps_in",    0, Pins("V11"), IOStandard("LVCMOS33")), # Bank 13, 3.3V.
    ("clk10_in",  0, Pins("J18"), IOStandard("LVCMOS18")),
    ("clk10_req", 0, Pins("M20"), IOStandard("LVCMOS18")),

    # TX amplifier enable.
    ("tx_amp_en", 0, Pins("G15"), IOStandard("LVCMOS18")),

    # RGMII Ethernet (RTL8211F, MDIO address 1).
    ("eth_clocks", 0,
        Subsignal("tx", Pins("D18"), Misc("SLEW=FAST")),
        Subsignal("rx", Pins("H16")),
        IOStandard("LVCMOS18"),
    ),
    ("eth", 0,
        Subsignal("rst_n",   Pins("B19")),
        Subsignal("mdio",    Pins("A20")),
        Subsignal("mdc",     Pins("B20")),
        Subsignal("rx_ctl",  Pins("G17")),
        Subsignal("rx_data", Pins("F16 E17 E19 E18")),
        Subsignal("tx_ctl",  Pins("F20"),             Misc("SLEW=FAST")),
        Subsignal("tx_data", Pins("F19 D20 D19 C20"), Misc("SLEW=FAST")),
        IOStandard("LVCMOS18"),
    ),

    # AD9361 SPI. Bank 34.
    ad9361_spi(clk="R19", cs_n="T20", mosi="P18", miso="T19"),

    # AD9361 data port, LVDS (ARCH-128): the chip's P1 receives on the
    # pairs named for receiving, its P0 sends on those for sending. Bank
    # 34; CTRL_OUT1, 2 and 6 in bank 35.
    ad9361_rfic(
        rx_clk="N20 P20", rx_frame="Y16 Y17",
        rx_data=["Y18 Y19", "V17 V18", "W18 W19", "R16 R17", "V20 W20", "W14 Y14"],
        tx_clk="N18 P19", tx_frame="V16 W16",
        tx_data=["T16 U17", "U18 U19", "U14 U15", "V12 W13", "T12 U12", "V15 W15"],
        rst_n="T17", enable="R18", txnrx="N17", en_agc="P16", sync="U20",
        ctrl="U13 T14 V13 T11",                 # CTRL_IN0-3.
        stat="T10 J15 J16 R14 P15 P14 K16 T15",  # CTRL_OUT0-7.
    ),
]

# The PS's settings that are the board's (ps7.py adds the design's): its
# banks' voltages, its package, its peripherals on MIO and its DDR.
#
# Origin of the settings: every value in PS7_CONFIG is copied from
# MicroPhase's E200 block design, hdl/projects/e200/system_bd.tcl, as added
# by patch/0001-add-three-ant-hdl-support-bump-to-v0.39.patch in
# https://github.com/MicroPhase/antsdr-fw-patch, tag v0.39 (commit
# 58b8018d596121c220f30e00749bafbe251744a6), which builds on Analog Devices'
# HDL repository (https://github.com/analogdevicesinc/hdl), with these
# changes: the PS Ethernet MAC (ENET0) and USB0 are off, which are the
# design's (MicroPhase enables ENET0 through EMIO, with MDIO; the E200 has
# no USB on the PS: MIO 28-39 and its reset on MIO 47 are unconnected in
# the schematic), and the DDR part.
# That file sets MT41J256M16 RE-125 (DDR3); the board carries a Micron
# MT41K256M16TW (DDR3L, 4 Gb x16; FBGA code D9SHD, as on the chip and
# in the schematic). Vivado's presets have it as MT41K256M16 RE-125 (RE and
# TW are packages of the same part); it differs from the MT41J entry only in
# tRC. The memory type stays DDR3 (1.5 V I/O) as in MicroPhase's design.

PS7_CONFIG = {
    "PCW_PRESET_BANK0_VOLTAGE"           : "LVCMOS 3.3V",
    "PCW_PRESET_BANK1_VOLTAGE"           : "LVCMOS 3.3V",
    "PCW_PACKAGE_NAME"                   : "clg400",
    "PCW_I2C0_PERIPHERAL_ENABLE"         : 1,
    "PCW_I2C0_I2C0_IO"                   : "MIO 10 .. 11",
    "PCW_SD0_PERIPHERAL_ENABLE"          : 1,
    "PCW_SDIO_PERIPHERAL_FREQMHZ"        : 50,
    "PCW_UART0_PERIPHERAL_ENABLE"        : 1,
    "PCW_UART0_UART0_IO"                 : "MIO 14 .. 15",
    "PCW_I2C1_PERIPHERAL_ENABLE"         : 0,
    "PCW_QSPI_PERIPHERAL_ENABLE"         : 1,
    "PCW_QSPI_GRP_SINGLE_SS_ENABLE"      : 1,
    "PCW_MIO_0_PULLUP"                   : "enabled",
    "PCW_MIO_9_PULLUP"                   : "enabled",
    "PCW_MIO_10_PULLUP"                  : "enabled",
    "PCW_MIO_11_PULLUP"                  : "enabled",
    "PCW_MIO_48_PULLUP"                  : "enabled",
    "PCW_MIO_49_PULLUP"                  : "disabled",
    "PCW_MIO_53_PULLUP"                  : "enabled",
    "PCW_UIPARAM_DDR_PARTNO"             : "MT41K256M16 RE-125",  # The board's DDR3L part.
    "PCW_UIPARAM_DDR_BUS_WIDTH"          : "16 Bit",
    "PCW_UIPARAM_DDR_USE_INTERNAL_VREF"  : 0,
    "PCW_UIPARAM_DDR_TRAIN_WRITE_LEVEL"  : 1,
    "PCW_UIPARAM_DDR_TRAIN_READ_GATE"    : 1,
    "PCW_UIPARAM_DDR_TRAIN_DATA_EYE"     : 1,
    "PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_0" : 0.048,
    "PCW_UIPARAM_DDR_DQS_TO_CLK_DELAY_1" : 0.050,
    "PCW_UIPARAM_DDR_BOARD_DELAY0"       : 0.241,
    "PCW_UIPARAM_DDR_BOARD_DELAY1"       : 0.240,
}

# Pin groups ------------------------------------------------------------------
#
# The chips' groups (pin_groups.py of the family) and the E200's own: the
# PHY's reset, the amplifier's enable, and the pins nothing uses.

PIN_GROUPS = PIN_CHIPS + (
    PinGroup("phy_reset", "constant", pins=("eth:rst_n",),
             why="a level, held high: it never changes (RST-002)"),
    PinGroup("rfic_static", "untimed", pins=("tx_amp_en",),
             why="the amplifier's enable: a level that follows a register and a mode"),
    PinGroup("unused", "unused",
             pins=("vctcxo_dac:sync_n", "vctcxo_dac:sclk", "vctcxo_dac:din", "pps_in", "clk10_in",
                   "clk10_req"),
             why="the trim DAC, the pulse input and the 10 MHz input: nothing drives or reads "
                 "them"),
)


# Platform --------------------------------------------------------------------

class Platform(Zynq7000Platform):
    """The AntSDR E200: its part, its pins, its pin groups and its facts,
    as the family's platform takes them (arch/zynq7000/platform.py)."""

    # The part and its speed grade -2, confirmed (ARCH-060).
    PART = "xc7z020clg400"
    SPEED_GRADE = -2

    # The fabric's pins, the PS's DDR (16-bit DDR3L, MT41K256M16: two
    # byte lanes, 15 row address bits) and settings, the pin groups.
    IO = _io
    PS_DDR_BYTES = 2
    PS_DDR_ADDRESS_BITS = 15
    PS7_CONFIG = PS7_CONFIG
    PIN_GROUPS = PIN_GROUPS

    # The reference, a whole number of Hz.
    CLK40_FREQ = 40_000_000

    # The delay groups of the two banks with input delays (ARCH-032):
    # bank 35 holds the RGMII receive pins, bank 34 the data port's.
    ETH_DELAY_GROUP = "delays_bank35"
    RFIC_DELAY_GROUP = "delays_bank34"

    # The AD9361's status lines CTRL_OUT1, 2 and 6, in bank 35 at 1.8 V
    # beside the Ethernet's pins, where the rest of the bus is in bank 34
    # (ARCH-128).
    PIN_STANDARDS = (("ad9361_rfic:stat", (1, 2, 6), "LVCMOS18"),)

    # The Ethernet PHY: its address, its set-up delay in seconds, and the
    # receive tap, the centre of its eye.
    PHY_ADDRESS = 1
    PHY_SETUP_DELAY = 100e-3
    RX_TAP = 30

    # The IQ stream's ring: the top 64 MiB of the board's 512 MiB, which
    # Linux's device tree keeps free.
    RING_BASE = 0x1c00_0000
    RING_SIZE = 0x0400_0000

    # The board's name, which the identifier carries; the build's name, the
    # prefix of its files.
    BOARD_NAME = "AntSDR E200"
    NAME = "antsdr_e200_platform"
