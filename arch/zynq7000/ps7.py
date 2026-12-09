#
# ps7.py: the Zynq processing system (PS7) of a Zynq-7000 board: its
# settings and its ports as the fabric uses them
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
# The top level's PS: LiteX's Zynq7000, used through its public members, as a
# submodule and not as the SoC's CPU; it is made inside the system, as its
# add_spi adds two constants to the SoC it finds. Its ports in use:
# FCLK_RESET0_N for the clocks, GP0 for the register bus, HP0 to HP2 for the
# memory, IRQ_F2P, SPI0 on the board's pads through EMIO, and EMIO GPIO 0 to 16
# as the PS's lines. Every AXI port runs on sys; FCLK_CLK0 to 3 are not built
# (ARCH-006).
#
# The settings are in two parts: the design's own, the same on every board
# (PS7_DESIGN, below), and the board's (its platform's PS7_CONFIG), which
# say how the board wires its PS: the banks' voltages, the package, the
# DDR, the console's UART, the flash and the other peripherals on MIO. A
# board may not set one of the design's (ps7_config refuses it).

from migen import ClockSignal, Module

from litex.soc.cores.cpu.zynq7000 import Zynq7000

from bitqan.common import module_tree
from bitqan.rfic.layouts import PS_LINE_IN, PS_LINE_OUT, PS_LINES
from bitqan.system.interface import GpioLines

PS7_DESIGN = {
    "PCW_GPIO_MIO_GPIO_ENABLE"           : 1,
    # The PS Ethernet MAC stays off: the Ethernet port belongs to the gateware
    # (ARCH-033).
    "PCW_ENET0_PERIPHERAL_ENABLE"        : 0,
    # HP0, HP1 and HP2 are turned on by the PS below (LiteX's
    # add_axi_hp_slave, 32 bits). No clock of the PS enters the fabric
    # (ARCH-006): both fabric clocks' ports are off, FCLK_RESET0_N stays
    # (it resets the PLL, ARCH-005). The two rates stay.
    "PCW_EN_CLK0_PORT"                   : 0,
    "PCW_EN_RST0_PORT"                   : 1,
    "PCW_EN_CLK1_PORT"                   : 0,
    "PCW_EN_RST1_PORT"                   : 0,
    "PCW_FPGA0_PERIPHERAL_FREQMHZ"       : 100.0,
    "PCW_FPGA1_PERIPHERAL_FREQMHZ"       : 200.0,
    "PCW_GPIO_EMIO_GPIO_ENABLE"          : 1,
    "PCW_GPIO_EMIO_GPIO_IO"              : 64,
    "PCW_SPI1_PERIPHERAL_ENABLE"         : 0,
    # SPI0 is the AD9361's, through EMIO: the PS below turns it on with
    # LiteX's add_spi() (PCW_SPI0_PERIPHERAL_ENABLE, PCW_SPI0_SPI0_IO), so
    # it is not set here. Its reference clock: 150 MHz, the IO PLL's
    # 1800 MHz / 12, as the QSPI's, which the loader's flash clock is made
    # for.
    "PCW_SPI_PERIPHERAL_FREQMHZ"         : 150,
    "PCW_TTC0_PERIPHERAL_ENABLE"         : 0,
    # USB0 off: the design uses no USB of the PS (the PS below removes its
    # power-fault input).
    "PCW_USB0_PERIPHERAL_ENABLE"         : 0,
    "PCW_USE_FABRIC_INTERRUPT"           : 1,
    "PCW_GPIO_MIO_GPIO_IO"               : "MIO",
    "PCW_IRQ_F2P_INTR"                   : 1,
    "PCW_IRQ_F2P_MODE"                   : "REVERSE",
}

# The memory ports: HP0 and HP1 for Linux's MAC, HP2 for the IQ stream.
PS_HP_PORTS = 3
PS_HP_DATA_BITS = 32

# The SPI controller the AD936x's SPI is on.
PS_SPI = 0

# The PS's GPIO controller as Linux numbers its lines, the MIO lines
# first, EMIO behind them, and its label in Linux's zynq-7000.dtsi.
PS_MIO_LINES = 54
PS_GPIO_LABEL = "gpio0"


def ps7_config(board):
    """The PS's settings: the design's and the board's together.

    board: the board's own settings, its platform's PS7_CONFIG. Returns
    the board's settings followed by the design's; a ValueError naming
    each setting the board would change of the design's."""
    taken = sorted(set(board) & set(PS7_DESIGN))
    if taken:
        raise ValueError("the board sets the design's PS settings: " + ", ".join(taken))
    return {**board, **PS7_DESIGN}


class PS(Module):
    """The processing system, its settings and its ports.

    Parameters:
        platform: the board's Platform: the PS's pins, PS7_CONFIG, the
                  board's settings, and PS_IP_NAME, the name of the
                  generated IP.
        spi_pads: the pads of the AD936x's SPI (clk, cs_n, mosi, miso).
        ps_lines: the Record of the PS's lines, as bitqan/rfic declares it:
                  `o` the lines 0 to 8 from the PS, `i` the lines 9 to 16 to
                  it.

    Signals and ports:
        reset_n (1, out, none): FCLK_RESET0_N.
        gp0: AXI3, 32-bit data and addresses, 12-bit IDs, in sys.
        hp:  the three AXI3 memory ports, 32-bit, 6-bit IDs, in sys.
        irq (16, in, none): IRQ_F2P.
        gpio_lines: GpioLines, the GPIO controller's lines by name as this
                    module wires them: the MIO lines unnamed, then each
                    EMIO line by its name in PS_LINES, a line of a wider
                    group by the group's name and its bit (ctrl0).

    No register of the fabric. Clock domain: none of its own; the ports'
    clock is sys.
    """

    def __init__(self, platform, spi_pads, ps_lines):
        """Builds the PS; the parameters are the class's."""
        self.submodules.zynq = zynq = Zynq7000(platform, "standard")
        zynq.set_ps7(name=platform.PS_IP_NAME, config=ps7_config(platform.PS7_CONFIG))

        # LiteX's three defaults that change (COMP-004): GP0 on sys, as
        # the HP ports; no FCLK_CLK0, whose port is off; no
        # USB0_VBUS_PWRFAULT, as USB0 is off.
        zynq.cpu_params["i_M_AXI_GP0_ACLK"] = ClockSignal("sys")
        del zynq.cpu_params["o_FCLK_CLK0"]
        del zynq.cpu_params["i_USB0_VBUS_PWRFAULT"]

        # LiteX's domain ps7 is left with nothing to clock: taken out with
        # its reset synchroniser, so that no domain without a clock and no
        # crossing without a row is in the design.
        module_tree.drop_domain(zynq, zynq.cd_ps7)

        # The ports the fabric uses.
        self.reset_n = zynq.cpu_params["o_FCLK_RESET0_N"]
        self.gp0 = zynq.pbus
        self.hp = tuple(zynq.add_axi_hp_slave(clock_domain="sys", data_width=PS_HP_DATA_BITS)
                        for _ in range(PS_HP_PORTS))
        self.irq = zynq.interrupt

        # SPI0 on the board's pads, through LiteX's own buffers.
        zynq.add_spi(PS_SPI, spi_pads)

        # The lines in their declared order: EMIO line 0 is rst_n, line 16
        # stat 7; each named as it is wired,
        # so that software finds a line by its name (ARCH-113).
        taken = {PS_LINE_OUT: 0, PS_LINE_IN: 0}
        names = [""] * PS_MIO_LINES
        for name, width, way in PS_LINES:
            side = ps_lines.o if way == PS_LINE_OUT else ps_lines.i
            start = taken[way]
            zynq.add_gpios([side[start + n] for n in range(width)],
                           pads_dir=way)
            taken[way] = start + width
            names += [name] if width == 1 else [f"{name}{bit}" for bit in range(width)]
        self.gpio_lines = GpioLines(PS_GPIO_LABEL, tuple(names))
