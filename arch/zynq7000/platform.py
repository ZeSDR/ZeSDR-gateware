#
# platform.py: the base of a Zynq-7000 board's LiteX platform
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
# The base of every Zynq-7000 board's platform: what a board's platform
# does with its facts, written once. A board's Platform derives from it and
# states its facts as class attributes: its part and grade, its pins
# (IO), its pin groups (PIN_GROUPS), its PS's DDR and settings, and the
# facts that reach the blocks through the board's interface (ARCH-080).
#
# The pin groups are the library's PinTiming groups, written with their
# fields as plain data: every fabric pin is in exactly one
# group (TIME-004), an untimed group says why it needs no timing
# (ARCH-007). A pin is named as LiteX's lookup_request names it,
# "resource:subsignal", or the resource alone; a differential pair by its
# P pin, which holds its N pin too.
#
# LiteX gives a subsignal one I/O standard for all its bits. A bus whose
# bits lie in banks of two voltages keeps its subsignal's standard on most
# of them, and the board's PIN_STANDARDS names the bits that take their
# bank's own (ARCH-128); their constraints are written after LiteX's, which
# they replace.

from dataclasses import replace

from litex.build.generic_platform import Pins, Subsignal
from litex.build.xilinx import Xilinx7SeriesPlatform

from bitqan.common.pin_timing import pin_constraints

# The kinds of group whose constraints the platform writes at its
# finalisation; the reference's period is its own, the unused pins have
# none.
PIN_WRITTEN = ("input", "output", "untimed")

# The DDR's lines per byte lane: a mask, a strobe pair and eight data.
PS_DDR_BYTE_BITS = 8

# A differential pair's two pins end in these: a group names the pair by
# its P pin, where its timing is stated, and its N pin is the pair's
# (TIME-004).
PIN_PAIR_P = "_p"
PIN_PAIR_N = "_n"


def ps7_io(ddr_bytes, ddr_address_bits):
    """The processing system's dedicated pins, as LiteX's Zynq7000 CPU
    requests them. They are fixed by the package, so they need no
    constraints (Pins(n) only gives the width) and are in no pin group.

    ddr_bytes: the DDR's byte lanes. ddr_address_bits: its row address
    lines. Returns LiteX's resources."""
    return [
        ("ps7_clk",   0, Pins(1)),
        ("ps7_porb",  0, Pins(1)),
        ("ps7_srstb", 0, Pins(1)),
        ("ps7_mio",   0, Pins(54)),
        ("ps7_ddram", 0,
            Subsignal("addr",    Pins(ddr_address_bits)),
            Subsignal("ba",      Pins(3)),
            Subsignal("cas_n",   Pins(1)),
            Subsignal("ck_n",    Pins(1)),
            Subsignal("ck_p",    Pins(1)),
            Subsignal("cke",     Pins(1)),
            Subsignal("cs_n",    Pins(1)),
            Subsignal("dm",      Pins(ddr_bytes)),
            Subsignal("dq",      Pins(ddr_bytes*PS_DDR_BYTE_BITS)),
            Subsignal("dqs_n",   Pins(ddr_bytes)),
            Subsignal("dqs_p",   Pins(ddr_bytes)),
            Subsignal("odt",     Pins(1)),
            Subsignal("ras_n",   Pins(1)),
            Subsignal("reset_n", Pins(1)),
            Subsignal("we_n",    Pins(1)),
            Subsignal("vrn",     Pins(1)),
            Subsignal("vrp",     Pins(1)),
        ),
    ]


def io_pins(io):
    """Every pin of a list of resources, by the names LiteX looks it up by.

    io: LiteX's resources. Returns the names: "resource:subsignal", or the
    resource alone where it has no subsignals."""
    names = []
    for name, _, *parts in io:
        subsignals = [p.name for p in parts if isinstance(p, Subsignal)]
        names += [f"{name}:{s}" for s in subsignals] or [name]
    return names


def pair_pins(names):
    """The pins that pairs named by their P pins hold: each name ending in
    PIN_PAIR_P, with its N pin beside it; every other name as it is.

    names: pins as the groups name them. Returns the names of the pins."""
    pins = []
    for name in names:
        pins.append(name)
        if name.endswith(PIN_PAIR_P):
            pins.append(name[:-len(PIN_PAIR_P)] + PIN_PAIR_N)
    return pins


def pin_group_problems(io, groups):
    """What keeps the pin groups from holding every pin exactly once.

    io: LiteX's resources. groups: the pin groups.
    Returns the problems' descriptions, empty when every pin of io is in
    exactly one group (its data pins or its clock, a pair by its P pin)
    and no group names a pin io does not have."""
    named = pair_pins([p for g in groups for p in g.ports()])
    pins = io_pins(io)
    problems = [f"{p} in no pin group" for p in pins if p not in named]
    problems += [f"{p} in {named.count(p)} pin groups" for p in sorted(set(named)) if named.count(p) > 1]
    problems += [f"{p} in a pin group but not a pin" for p in sorted(set(named) - set(pins))]
    return problems


# Platform --------------------------------------------------------------------

class Platform(Xilinx7SeriesPlatform):
    """A Zynq-7000 board: its part, its pins, its pin groups and its facts.

    A board's platform derives from it and sets, as class attributes:
    PART and SPEED_GRADE; IO, its fabric's pins; PS_DDR_BYTES and
    PS_DDR_ADDRESS_BITS, its DDR; PS7_CONFIG, its PS's own settings
    (ps7.py adds the design's); PIN_GROUPS; CLK40_FREQ, its reference;
    ETH_DELAY_GROUP and RFIC_DELAY_GROUP, the delay groups of its two
    banks with input delays (ARCH-032); PIN_STANDARDS, the bits of a bus
    whose standard is not their subsignal's (ARCH-128), as tuples of the
    pin, its bits and their standard, empty by default; PHY_ADDRESS,
    PHY_SETUP_DELAY and
    RX_TAP, its Ethernet PHY's; RING_BASE and RING_SIZE, the IQ stream's
    ring; BOARD_NAME, which the identifier carries; NAME, the build's
    name and the prefix of its files: the board's module's name with
    _platform, as the Makefile derives it from BOARD.

    pin_groups is the list of pin groups; the facts reach the blocks
    through the board's interface (ARCH-080). No clock domain, no
    register."""

    # The delay references' clock, the same on every board, a whole number
    # of Hz, which the blocks divide into whole clocks; sys's rate is the
    # library's SYS_CLK_FREQ, every board's alike (ARCH-004).
    DELAY_CLK_FREQ = 200_000_000

    # The PS's IP's name.
    PS_IP_NAME = "Zynq"

    # A board whose every pin takes its subsignal's standard names none.
    PIN_STANDARDS = ()

    def __init__(self):
        """Make the platform for Vivado, with its pins and groups."""
        Xilinx7SeriesPlatform.__init__(self, f"{self.PART}{self.SPEED_GRADE}",
                                       self.IO + ps7_io(self.PS_DDR_BYTES,
                                                        self.PS_DDR_ADDRESS_BITS),
                                       toolchain="vivado", name=self.NAME)
        self.pin_groups = self.PIN_GROUPS

    def check_pin_groups(self):
        """Refuse pin groups that do not hold every pin exactly once.

        Returns nothing; a ValueError naming each pin that is wrong, so
        that the build stops before Vivado starts."""
        problems = pin_group_problems(self.IO, self.pin_groups)
        if problems:
            raise ValueError("pin groups: " + "; ".join(problems))

    def port(self, pin):
        """A pin's port in the generated sources, as LiteX names a
        requested pad: "resource_subsignal", a bus as "name[*]".

        pin: the pin as the groups name it. Returns the port's name, or
        None for a pin the design did not request."""
        resource, _, subsignal = pin.partition(":")
        record = self.lookup_request(resource, loose=True)
        signal = getattr(record, subsignal) if record is not None and subsignal else record
        if signal is None:
            return None
        return pin.replace(":", "_") + ("[*]" if len(signal) > 1 else "")

    def requested_groups(self):
        """The groups whose constraints the platform writes, by their
        ports: a timed group whose clock and pins the design requested,
        an untimed group with those of its pins it requested.

        Returns the PinGroups, by the ports' names."""
        groups = []
        for group in self.pin_groups:
            pins = tuple(p for p in map(self.port, group.pins) if p)
            clock = self.port(group.clock) if group.clock else ""
            if group.kind not in PIN_WRITTEN or not pins or (group.clock and not clock):
                continue
            if clock and len(pins) < len(group.pins):
                continue
            groups.append(replace(group, pins=pins, clock=clock))
        return groups

    def standard_commands(self):
        """The constraints of PIN_STANDARDS: each named bit's standard,
        for the pins the design requested (ARCH-128).

        Returns the XDC commands; a ValueError for a bit that its pin does
        not have."""
        commands = []
        for pin, bits, standard in self.PIN_STANDARDS:
            port = self.port(pin)
            if port is None:
                continue
            resource, _, subsignal = pin.partition(":")
            width = len(getattr(self.lookup_request(resource), subsignal))
            if any(bit not in range(width) for bit in bits):
                raise ValueError(f"PIN_STANDARDS: {pin} has bits 0 to {width - 1}")
            ports = " ".join(f"{port.removesuffix('[*]')}[{bit}]" for bit in bits)
            commands.append(f"set_property IOSTANDARD {standard} [get_ports {{{ports}}}]")
        return commands

    def do_finalize(self, fragment):
        """At LiteX's finalisation: the reference's period at its pin, the
        Zynq IP's three changes, the constraints of every group the design
        requested (TIME-004, ARCH-007), and the standards of PIN_STANDARDS
        after LiteX's own (ARCH-128).

        fragment: the design, as LiteX finalises it."""
        Xilinx7SeriesPlatform.do_finalize(self, fragment)
        self.add_period_constraint(self.lookup_request("clk40", loose=True), 1e9/self.CLK40_FREQ)
        self.toolchain.additional_xdc_commands += pin_constraints(self.requested_groups())
        self.toolchain.additional_xdc_commands += self.standard_commands()

        # The Zynq IP: no synthesis checkpoint of its own, inserted before
        # LiteX's command that generates it; its own constraints (Zynq.xdc)
        # disabled after it; LiteX's synth_ip removed, so that the IP is
        # synthesised with the design. A design without the PS has no Zynq
        # IP: nothing to change.
        ip = self.PS_IP_NAME
        commands = self.toolchain.pre_synthesis_commands
        for n, c in enumerate(commands):
            if isinstance(c, str) and c.startswith(f"generate_target all [get_ips {ip}]"):
                commands.insert(n, f"set_property GENERATE_SYNTH_CHECKPOINT false "
                                   f"[get_files -quiet {ip}.xci]")
                commands.append(f"set_property IS_ENABLED false [get_files -quiet -of_objects "
                                f"[get_ips -quiet {ip}] -filter {{{{FILE_TYPE == XDC}}}}]")
                break
        commands[:] = [c for c in commands if not (isinstance(c, str) and c.startswith("synth_ip "))]
