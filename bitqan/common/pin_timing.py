#
# pin_timing.py: PinTiming, every pin group's timing in the constraints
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
# The library's PinTiming: a description per pin group, in the board's
# module, and the constraints written from it into the build (TIME-004,
# ARCH-007, ARCH-061):
#
#   PinGroup        a group's description
#   pin_constraints the constraints of the groups: each clock at its pin,
#                   input delays against a virtual clock, output delays
#                   against the forwarded clock, false paths, IOB
#
# That every pin is in exactly one group is the board's platform's to
# check.

from dataclasses import dataclass

# The kinds of a group, the timed ones among them, and a group's edges.
PIN_KINDS = ("input", "output", "untimed", "constant", "reference", "unused")
PIN_TIMED = ("input", "output")
PIN_EDGES = ("rising", "both")

# The name of a timed group's clock, which a block's domain on that clock is
# known by after synthesis.
PIN_CLOCK = "{}_clk"

# The name of an input group's virtual clock, which launches its data.
PIN_VIRTUAL_CLOCK = "{}_virtual"

# The cells that drive a forwarded clock, each with its clock pin: the
# output cell in the port's fan-in, found from the port, as LiteX names an
# instance by its order in the design: an ODDR, or an OSERDESE2 where the
# group's lines leave through serialisers.
PIN_OUTPUT_CELLS = {"ODDR": "C", "OSERDESE2": "CLK"}
PIN_OUTPUT_CELL = "ODDR"


@dataclass(frozen=True)
class PinGroup:
    """A pin group's timing, as the board's module describes it.

    name:      the group's name, which its clocks and messages carry.
    kind:      one of PIN_KINDS: "input" (data with a clock from outside),
               "output" (data with a forwarded clock), "untimed" (no
               relation to any clock), "constant" (outputs the design
               drives with a constant: no path, no constraint),
               "reference" (a clock at its pin without data), "unused"
               (pins nothing requests).
    pins:      the data pins, by their port names.
    clock:     the clock's port; for "output" the forwarded clock's, whose
               driving cell is found from it (forwarded_source()).
    cell:      for "output", the kind of the cell that drives the
               forwarded clock, a key of PIN_OUTPUT_CELLS.
    period:    the clock's period in ns.
    edges:     "rising", or "both" (DDR).
    max, min:  the data's delay against the clock outside the device, in
               ns.
    source:    where `max` and `min` come from (the other chip's data
               sheet).
    in_iob:    the pins' registers must be in the I/O cell.
    why:       for "untimed" and "constant", what the pins are and why
               they need no timing.
    """
    name: str
    kind: str
    pins: tuple = ()
    clock: str = ""
    period: float = 0.0
    edges: str = "rising"
    max: float = 0.0
    min: float = 0.0
    source: str = ""
    in_iob: bool = False
    why: str = ""
    cell: str = PIN_OUTPUT_CELL

    def __post_init__(self):
        """Refuses a group that misses what its kind needs."""
        if self.kind not in PIN_KINDS or self.edges not in PIN_EDGES:
            raise ValueError(f"{self.name}: kind or edges unknown")
        if self.cell not in PIN_OUTPUT_CELLS:
            raise ValueError(f"{self.name}: output cell {self.cell} unknown")
        if self.kind in PIN_TIMED and not (self.pins and self.clock and self.period and
                                           self.source):
            raise ValueError(f"{self.name}: a timed group needs pins, its clock and a source")
        if self.kind == "reference" and not (self.clock and self.period):
            raise ValueError(f"{self.name}: a reference needs its clock and period")
        if self.kind in ("untimed", "constant") and not (self.pins and self.why):
            raise ValueError(f"{self.name}: a group of kind {self.kind} needs its pins and why")

    def ports(self):
        """Every port the group holds: its pins and its clock's."""
        return tuple(self.pins) + ((self.clock,) if self.clock else ())


def _ports(names):
    """A Tcl expression for ports by name."""
    return f"[get_ports {{{' '.join(names)}}}]"


def forwarded_source(port, kind):
    """The pin a forwarded clock is generated from: the clock pin of the
    output cell in the port's fan-in, as a Tcl expression that holds on
    the elaborated netlist, where the cell drives the port, and on the
    synthesised one, where a buffer stands between.

    port: the forwarded clock's port. kind: the cell's, a key of
    PIN_OUTPUT_CELLS. Returns the expression."""
    fanin = f"[all_fanin -flat -startpoints_only {_ports([port])}]"
    cell = f"[get_cells -filter {{REF_NAME == {kind}}} -of_objects {fanin}]"
    return f"[get_pins -filter {{REF_PIN_NAME == {PIN_OUTPUT_CELLS[kind]}}} -of_objects {cell}]"


def _delays(command, clock, group):
    """The commands of a group's delays against `clock`: max and min, and
    for both edges the falling ones beside them."""
    pins = _ports(group.pins)
    lines = [f"{command} -clock {clock} -max {group.max:.3f} {pins}",
             f"{command} -clock {clock} -min {group.min:.3f} {pins}"]
    if group.edges == "both":
        lines += [f"{command} -clock {clock} -clock_fall -max {group.max:.3f} -add_delay {pins}",
                  f"{command} -clock {clock} -clock_fall -min {group.min:.3f} -add_delay {pins}"]
    return lines


def _group_constraints(group):
    """The constraints of one group, as XDC lines."""
    clock = PIN_CLOCK.format(group.name)
    if group.kind == "input":
        # The data is launched by a virtual clock and taken by the real one,
        # so that a clock's margin to itself does not fall on the pins
        # (ARCH-061).
        virtual = PIN_VIRTUAL_CLOCK.format(group.name)
        return [f"# {group.name}: delays from {group.source}",
                f"create_clock -name {clock} -period {group.period:.3f} {_ports([group.clock])}",
                f"create_clock -name {virtual} -period {group.period:.3f}",
                *_delays("set_input_delay", virtual, group)]
    if group.kind == "output":
        return [f"# {group.name}: delays from {group.source}",
                f"create_generated_clock -name {clock} "
                f"-source {forwarded_source(group.clock, group.cell)} "
                f"-multiply_by 1 {_ports([group.clock])}",
                *_delays("set_output_delay", clock, group)]
    if group.kind == "untimed":
        # ARCH-007: named, with its reason, and a false path through
        # the pins' nets, which takes a path from an input and one to an
        # output alike.
        return [f"# {group.name}: untimed, {group.why}",
                f"set_false_path -through [get_nets -of_objects {_ports(group.pins)}]"]
    if group.kind == "reference":
        return [f"create_clock -name {clock} -period {group.period:.3f} {_ports([group.clock])}"]
    return []


def pin_constraints(groups):
    """The constraints of every group, as XDC lines: a clock that enters
    at a pin is defined on the pin, so that its buffer's delay is in the
    timing model (TIME-004)."""
    lines = []
    for group in groups:
        lines += _group_constraints(group)
        if group.in_iob:
            lines.append(f"set_property IOB TRUE {_ports(group.pins)}")
    return lines

