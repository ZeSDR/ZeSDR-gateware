#
# flow.py: the build's order, for any design: the checks, the constraints and
# the build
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
# The top level's build's order, steps 3 to 10, for the system with its
# platform and pin groups: the system's script runs it. LiteX finalises a
# design, writes its sources and runs Vivado inside one call; what the top
# level adds is put into the toolchain's commands before that call, so the
# design is finalised here first:
#
#   3  the design finalised, after the library's check that no crossing
#      mechanism is used outside a shell, which needs it unfinalised;
#   4  the checks, each stopping the build with one line; a domain on
#      another's clock without a reset taken as that domain;
#   5  the crossings' list;
#   6  the bounds and the margin before placement;
#   7  the bitstream's settings in front of write_bitstream;
#   8  Vivado's settings as the build's arguments;
#   9  the export;
#   10 LiteX's build: the sources, the constraints, Vivado's script, and
#      with Vivado the bitstream; the synchronisers' stages named after
#      what they drive (the library's CROSSING_LOWERING), a DualPortRom
#      one xpm_memory_dprom (its ROM_LOWERING), its contents' file a
#      source of the project (add_rom_sources).
#
# A gate, when one is given, joins the order at its four points: its
# problems with the list before Vivado, its commands in Vivado's script,
# what it keeps of the names the build gave, and its verdict on the build.

from pathlib import Path

from migen import ClockSignal
from migen.fhdl.structure import _Assign

from litex.soc.integration.builder import Builder

from bitqan.common import module_tree
from bitqan.common.crossing_list import (CROSSING_LOWERING, bare_crossings, bound_commands,
                                         check_domains, mark_values)
from bitqan.common.dual_port_rom import ROM_LOWERING, add_rom_sources
from bitqan.common.export.rows import ExportRefused
from bitqan.system import build, crossings

# Vivado's directory inside the build's.
FLOW_VIVADO_DIR = "gateware"


class Refused(Exception):
    """The build stops before Vivado: a line per problem."""


def clock_aliases(fragment):
    """The domains of a finalised design that run on another domain's clock
    and have no reset: LiteX's FreqMeter makes one, `fmeter`, on the clock
    it measures. For timing such a domain is the other: its clock is that
    clock, its crossings are that domain's, and it needs neither a period
    nor a reset row of its own.

    fragment: the design's fragment. Returns {alias: domain}."""
    clocks = {cd.clk: cd.name for cd in fragment.clock_domains}
    aliases = {}
    for cd in fragment.clock_domains:
        sources = [s.r for s in fragment.comb if isinstance(s, _Assign) and s.l is cd.clk]
        source = sources[0] if len(sources) == 1 else None
        base = source.cd if isinstance(source, ClockSignal) else clocks.get(source)
        if cd.rst is None and base not in (None, cd.name):
            aliases[cd.name] = base
    return aliases


def generate(design, directory, *, references, pin_clocks, periods, checks, vivado, export,
             gate=None):
    """Steps 3 to 10 of the build's order.

    design:    the System, not finalised.
    directory: the build's directory; Vivado's is its `gateware`.
    references: the clocks that enter at a pin and have no domain, by
               their ports (the 40 MHz reference).
    pin_clocks: {domain: clock name} of the domains whose clock enters at a
               pin: their pin group's clock.
    periods:   {domain: period in ns}, for the bounds and the domains'
               check.
    checks:    functions of the finalised design, each giving problems.
    vivado:    run Vivado.
    export:    a function (design, directory) writing the export's tree
               into the directory `export`.
    gate:      None, or an object with problems(rows),
               prepare(platform, clocks), names(design, vns, rows,
               aliases, directory) and judge(directory, name).
    Returns the exit code: 0, or the gate's verdict. Raises Refused
    before Vivado, also for a row of the crossings' list whose upstream
    class is missing and for a check of the export that fails."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    platform = design.platform

    # 3. The library's check of the sources, then the finalisation.
    bare = [f"crossing mechanism {cls} at {where}, outside a shell"
            for where, cls in bare_crossings(design)]
    design.finalize()

    # 4, 5. The checks and the crossings' list; a row that names an upstream
    # class the design lacks stops the build here.
    try:
        rows = crossings.rows_of(design)
    except crossings.UpstreamMissing as error:
        raise Refused("\n".join(bare + [str(error)])) from None
    aliases = clock_aliases(module_tree.fragment(design))
    domains = [cd.name for cd in module_tree.clock_domains(design) if cd.name not in aliases]
    reset_less = [cd.name for cd in module_tree.clock_domains(design) if cd.rst is None]
    problems = bare + [p for check in checks for p in check(design)]
    problems += check_domains(domains, rows, periods, reset_less)
    if gate is not None:
        problems += gate.problems(rows)
    if problems:
        raise Refused("\n".join(problems))

    # Every other domain's clock net keeps its name through synthesis, so
    # that the constraints find it by its domain.
    for cd in module_tree.clock_domains(design):
        if cd.name not in pin_clocks and cd.name not in aliases:
            cd.clk.attr.add("keep")

    # 6, 7. The bounds before placement, each value crossing's over its
    # marked registers; the margin and the bitstream's settings by
    # build.py; the gate's own commands.
    clocks = [build.domain_clock(d, pin_clocks.get(d)) for d in domains] + \
        [build.port_clock(r) for r in references]
    named = {c[0]: build.clock_object(c) for c in clocks}
    mark_values(design)
    platform.toolchain.pre_placement_commands += bound_commands(rows, periods, named)
    build.add_to_build(platform, clocks)
    if gate is not None:
        gate.prepare(platform, clocks)

    # 10's sources beside the Verilog: each DualPortRom's contents' file.
    add_rom_sources(platform, design)

    # 9. The export, before LiteX's build; a check of it that fails stops
    # the build as the checks above do.
    try:
        export(design, directory / "export")
    except ExportRefused as error:
        raise Refused(str(error)) from None

    # 8, 10. LiteX's build with Vivado's settings.
    gateware = directory / FLOW_VIVADO_DIR
    vns = Builder(design, output_dir=str(directory), gateware_dir=str(gateware),
                  compile_software=False, compile_gateware=vivado).build(
        special_overrides={**CROSSING_LOWERING, **ROM_LOWERING}, **build.BUILD_VIVADO)

    # The gate's names from the build, and its verdict on a Vivado build.
    if gate is None:
        return 0
    gate.names(design, vns, rows, aliases, directory)
    return gate.judge(directory, platform.name) if vivado else 0
