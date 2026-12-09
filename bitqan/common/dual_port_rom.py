#
# dual_port_rom.py: DualPortRom, a table of constants read by two ports in
#   one block RAM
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
# The library's DualPortRom: Migen's Memory with its contents and two read
# ports, which the simulator and every test take as a Memory, and which the
# build lowers to Xilinx's xpm_memory_dprom in one block RAM (ROM_LOWERING).
# The macro keeps the two ports in one module of its own, read
# with the clock, its contents from a file the build writes beside the sources
# and adds to Vivado's project as a source of its own (add_rom_sources), so
# that the project's synthesis finds it by name. The read latency of each port
# is the Memory's, one clock; the output register a port's user puts behind it
# stays the user's (IF-002, ARCH-089).

from migen import ClockSignal, Memory, Module
from migen.fhdl.specials import Special, SPECIAL_INPUT, SPECIAL_OUTPUT
from migen.fhdl.verilog import _printexpr as verilog_expression

from bitqan.common import module_tree

# The macro and its fixed settings: one block RAM, both ports on one
# clock, each read with the clock (READ_LATENCY 1: the block RAM's own
# read register), no ECC, no sleep.
ROM_MACRO = "xpm_memory_dprom"
ROM_PRIMITIVE = "block"
ROM_READ_LATENCY = 1
ROM_PORTS = ("a", "b")
# The file of the contents takes this suffix: the macro reads .mem alone.
ROM_INIT_SUFFIX = ".mem"


class DualPortRom(Memory):
    """A table of constants in one block RAM, read by two ports.

    Built as Migen's Memory(width, depth, init, name=None), `init` needed;
    its two ports come from get_port(has_re=True, clock_domain=...), read
    with the clock, both in one domain, none written. In simulation and in
    every check of the design it is a Memory; the build lowers it with
    ROM_LOWERING to one xpm_memory_dprom (`XpmDualPortRom`).
    No stream, no register. Clock domain: its ports'.
    """


def rom_ports(rom):
    """The two ports of a DualPortRom, checked against what the macro
    takes: two, each read with the clock and with its read enable, none
    written, both on one clock; and its contents given.

    rom: the DualPortRom. Returns its two ports, a then b.
    Raises ValueError on anything else."""
    ports = rom.ports
    if rom.init is None:
        raise ValueError(f"DualPortRom {rom.name_override}: no contents")
    if len(ports) != len(ROM_PORTS):
        raise ValueError(f"DualPortRom {rom.name_override}: {len(ports)} ports, not 2")
    for port in ports:
        if port.we is not None or port.async_read or port.re is None:
            raise ValueError(f"DualPortRom {rom.name_override}: a port not read with the "
                             "clock and its enable alone")
    # A clock is its domain's ClockSignal, or its net once lowered.
    domain = lambda c: c.cd if isinstance(c, ClockSignal) else id(c)
    if domain(ports[0].clock) != domain(ports[1].clock):
        raise ValueError(f"DualPortRom {rom.name_override}: ports in two domains")
    return ports


class XpmInstance(Special):
    """The xpm_memory_dprom that stands for one DualPortRom in the
    generated sources, named as the memory, so that the build's names of
    the memory (memories.json, blocks.json) are the instance's and its
    block RAM's cells carry them.

    rom: the DualPortRom, its ports checked by rom_ports().
    """

    def __init__(self, rom):
        """Takes the memory and checks its ports; the argument is the
        class's."""
        Special.__init__(self)
        self.rom = rom
        self.ports = rom_ports(rom)

    def iter_expressions(self):
        """Each port's clock, address and enable in, its read data out."""
        for port in self.ports:
            for attr, direction in (("clock", SPECIAL_INPUT), ("adr", SPECIAL_INPUT),
                                    ("re", SPECIAL_INPUT), ("dat_r", SPECIAL_OUTPUT)):
                yield port, attr, direction

    @staticmethod
    def emit_verilog(instance, ns, add_data_file):
        """The macro's instance and its contents' file.

        instance: the XpmInstance. ns: the build's names. add_data_file:
        writes a file beside the sources and returns its name.
        Returns the instance's Verilog."""
        rom = instance.rom
        name = ns.get_name(rom)
        expression = lambda e: verilog_expression(ns, e)[0]

        # The contents, a word a line in hex, as the macro reads them.
        digits = (rom.width + 3) // 4
        init = add_data_file(name + ROM_INIT_SUFFIX,
                             "".join(f"{word:0{digits}x}\n" for word in rom.init))

        # The settings: the size, the primitive, the contents, and per port
        # its width, address and latency; every pin named, the ECC's
        # outputs open.
        parameters = {
            "MEMORY_SIZE": rom.width * rom.depth,
            "MEMORY_PRIMITIVE": f'"{ROM_PRIMITIVE}"',
            "CLOCKING_MODE": '"common_clock"',
            "MEMORY_INIT_FILE": f'"{init}"',
            "ECC_MODE": '"no_ecc"',
            "WAKEUP_TIME": '"disable_sleep"',
        }
        connections = {"sleep": "1'd0"}
        for letter, port in zip(ROM_PORTS, instance.ports):
            parameters.update({
                f"READ_DATA_WIDTH_{letter.upper()}": rom.width,
                f"ADDR_WIDTH_{letter.upper()}": len(port.adr),
                f"READ_LATENCY_{letter.upper()}": ROM_READ_LATENCY,
            })
            connections.update({
                f"clk{letter}": expression(port.clock),
                f"rst{letter}": "1'd0",
                f"en{letter}": expression(port.re),
                f"regce{letter}": "1'd1",
                f"addr{letter}": expression(port.adr),
                f"injectsbiterr{letter}": "1'd0",
                f"injectdbiterr{letter}": "1'd0",
                f"dout{letter}": expression(port.dat_r),
                f"sbiterr{letter}": "",
                f"dbiterr{letter}": "",
            })

        # The instance, named as the memory.
        settings = ",\n".join(f"\t.{k}({v})" for k, v in parameters.items())
        pins = ",\n".join(f"\t.{k}({v})" for k, v in connections.items())
        return (f"// DualPortRom {name}: {rom.depth} words x {rom.width} bits, "
                f"{ROM_MACRO} in one block RAM\n"
                f"{ROM_MACRO} #(\n{settings}\n) {name} (\n{pins}\n);\n\n")


class XpmDualPortRom:
    """The build's lowering of a DualPortRom: its XpmInstance in place of
    the Memory's own Verilog. Given to the build as ROM_LOWERING; the
    simulator keeps the Memory."""

    @staticmethod
    def lower(rom):
        """A module holding the memory's XpmInstance."""
        module = Module()
        module.specials += XpmInstance(rom)
        return module


# The lowering the build takes beside LiteX's own (its special_overrides).
ROM_LOWERING = {DualPortRom: XpmDualPortRom}


def add_rom_sources(platform, design):
    """Each DualPortRom's contents' file a source of Vivado's project, so
    that the macro's MEMORY_INIT_FILE is among the project's files: the
    file's name is the memory's in the generated sources, which the
    toolchain's project commands take once the build has named it, and
    they run before the sources are read. The name is a plain identifier,
    so the command needs no braces, which LiteX would format a second
    time with the build's name.

    platform: the Xilinx platform whose Vivado builds the design.
    design:   the finalised design.
    """
    # In the order the tables were made (their DUID), as the specials are
    # a set, whose order differs from run to run (TIME-002).
    roms = (s for s in module_tree.specials(design) if isinstance(s, DualPortRom))
    for rom in sorted(roms, key=lambda rom: rom.duid):
        platform.toolchain.project_commands.add(
            "add_files {rom}" + ROM_INIT_SUFFIX, rom=rom)
