#
# crossing_list.py: the crossings' list and its bound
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
# The one list of every crossing of the design (CDC-002, CDC-003, ARCH-031).
# Each of the five crossing shells carries its row as `crossing`; a block that
# holds an upstream core declares the core's crossings as rows in its attribute
# `upstream_crossings` (ARCH-080). What the top level calls:
#
#   collect          the list, by walking the design's modules
#   bare_crossings   the places where an upstream crossing mechanism is
#                    used outside a shell and outside an upstream core
#   check_domains    every clock domain has a period and a reset row
#   mark_values      each value crossing's registers marked with its place
#   bound_commands   the maximum delay and the bus skew of every pair of
#                    domains a value or a stream crosses, and the bus skew
#                    of every value crossing
#   CROSSING_LOWERING
#                    LiteX's lowering of MultiReg for the build, each stage
#                    named after the signal the synchroniser drives
#
# The design declares no clock group: the bound takes its place. Writing
# the list and giving the bound to Vivado are the top level's.

from collections import Counter
from dataclasses import dataclass, replace

from migen import Signal
from migen.genlib import cdc, fifo
from migen.genlib.resetsync import AsyncResetSynchronizer
from litex.build.xilinx.common import XilinxMultiRegImpl
from litex.gen.genlib import cdc as litex_cdc
from litex.soc.interconnect import stream

from bitqan.common import module_tree

# The kinds of crossing, one per shell (CDC-001), and those that need a
# source domain: only a level crosses without its clock.
CROSSING_KINDS = ("bit", "pulse", "value", "stream", "reset")
CROSSING_CLOCKED = ("pulse", "value", "stream")

# The kinds that carry several bits and so give their pair of domains a
# bound; a stream bounds both directions, its read pointer crossing back.
CROSSING_BOUNDED = ("value", "stream")

# A value crossing keeps its own bus skew, from its holding register and its
# request into their first stages, within the destination's period divided by
# CROSSING_VALUE_SKEW_DIVISOR (ARCH-031). Its registers carry the attribute
# CROSSING_VALUE_MARK, its place, which the bound selects them by.
CROSSING_VALUE_SKEW_DIVISOR = 2
CROSSING_VALUE_MARK = "value_crossing"
CROSSING_VALUE_REGISTERS = "[filter [all_registers -clock {}] {{{{%s == \"{}\"}}}}]" % \
    CROSSING_VALUE_MARK

# Upstream's crossing mechanisms, which only the shells and upstream cores
# hold (CDC-001): specials, and modules.
CROSSING_SPECIALS = (cdc.MultiReg, AsyncResetSynchronizer)
CROSSING_MODULES = (cdc.PulseSynchronizer, cdc.BusSynchronizer, cdc.BlindTransfer,
                    cdc.ElasticBuffer, cdc.Gearbox, cdc.GrayCounter, fifo.AsyncFIFO,
                    fifo.AsyncFIFOBuffered, litex_cdc.BusSynchronizer, litex_cdc.ElasticBuffer,
                    stream.AsyncFIFO, stream.ClockDomainCrossing)

# A domain's clock in the constraints, by the net Migen names `<domain>_clk`;
# and what set_bus_skew takes in place of a clock (a clock is refused there):
# the registers of the source's clock, and the synchronisers' first stages
# of the destination's, which LiteX's lowering of MultiReg marks mr_ff.
# Braces doubled for LiteX's formatting of the commands.
CROSSING_CLOCK = "[get_clocks -of_objects [get_nets {}_clk]]"
CROSSING_REGISTERS = "[all_registers -clock {}]"
CROSSING_FIRST_STAGES = "[filter [all_registers -clock {}] {{{{mr_ff == TRUE}}}}]"


class NamedStages:
    """LiteX's Xilinx lowering of Migen's MultiReg, its stages named after
    the signal the synchroniser drives: LiteX names them after its own
    lowering module (impl_xilinxmultiregimplN), so that the build cannot
    give a stage to the block or the crossing that holds it. Given to the build as
    CROSSING_LOWERING; the simulator keeps its own."""

    @staticmethod
    def lower(special):
        """The two stages of one MultiReg, ASYNC_REG and LiteX's mark of the
        first, each named after `o` where `o` is a signal; the first also
        with the attributes the MultiReg carries as `first_stage_attr`
        (a value crossing's mark)."""
        impl = XilinxMultiRegImpl(special.i, special.o, special.odomain, special.n)
        if isinstance(special.o, Signal):
            for stage in impl.regs:
                stage.related = special.o
        impl.regs[0].attr.update(getattr(special, "first_stage_attr", ()))
        return impl


# The lowering the build takes beside LiteX's own (its special_overrides).
CROSSING_LOWERING = {cdc.MultiReg: NamedStages}


@dataclass(frozen=True)
class CrossingRow:
    """A row of the crossings' list.

    kind:     one of CROSSING_KINDS.
    cd_from:  the source domain's name; None for a level without a clock
              (a pin, a primitive's output, a domain's reset net).
    cd_to:    the destination domain's name.
    bits:     what crosses: the width, or a stream's word with its marks.
    where:    the crossing's place in the design, by its modules' names.
    upstream: for a crossing inside an upstream core, the core's class;
              empty for one of the five shells.
    """
    kind: str
    cd_from: str | None
    cd_to: str
    bits: int
    where: str = ""
    upstream: str = ""

    def __post_init__(self):
        """Refuses a kind that is none of the five, a pulse, a value or a
        stream without a source domain, and a crossing from a domain into
        itself."""
        if self.kind not in CROSSING_KINDS:
            raise ValueError(f"a crossing of kind {self.kind!r}")
        if self.cd_from is None and self.kind in CROSSING_CLOCKED:
            raise ValueError(f"a {self.kind} crossing without a source domain")
        if self.cd_from == self.cd_to:
            raise ValueError(f"a crossing from {self.cd_to!r} into itself")


def places(module, prefix=""):
    """Every module of a design with its place, a module before those
    below it; a shell's insides are its own and not walked.

    module: the design's top module (or any module below it).
    prefix: the name of `module`'s place.

    Yields (place, module).
    """
    yield prefix, module
    if isinstance(getattr(module, "crossing", None), CrossingRow):
        return
    for name, child in module_tree.children(module):
        yield from places(child, module_tree.place(prefix, name))


def collect(module, prefix=""):
    """The crossings' list of a design: a row for each crossing shell, with
    its place, and the rows of every module's `upstream_crossings`, placed
    below that module.

    module, prefix: as places() takes them.

    Returns a list of CrossingRow, in the order of the walk.
    """
    rows = []
    for place, part in places(module, prefix):
        # A shell is one row; an upstream core's crossings are as its
        # block declares them.
        shell = getattr(part, "crossing", None)
        if isinstance(shell, CrossingRow):
            rows.append(replace(shell, where=place))
        else:
            rows += [replace(row, where=module_tree.place(place, row.where))
                     for row in getattr(part, "upstream_crossings", ())]
    return rows


def mark_values(module):
    """Marks the registers of every value crossing of a design with its
    place (CROSSING_VALUE_MARK), which its bound selects them by; the
    shell's `mark` does it.

    module: the design's top module.
    """
    for place, part in places(module):
        shell = getattr(part, "crossing", None)
        if isinstance(shell, CrossingRow) and shell.kind == "value":
            part.mark(place)


def bare_crossings(module, prefix=""):
    """The places where an upstream crossing mechanism is used by itself:
    outside the five shells and outside the upstream cores whose crossings
    their blocks declare, each at the place its rows name. The design must not be finalised yet, as
    finalising merges every submodule's specials into its parent's. A
    module below it may be: LiteX's stream.Pipeline finalises itself when
    it is made, and its specials are then its own fragment's, where the
    walk still finds them.

    Returns a list of (place, class name); empty for a design that is
    right.
    """
    if module.finalized and not prefix:
        raise ValueError("the walk needs the design before it is finalised")

    # A shell may hold them; so may an upstream core, at the places that
    # its block's declared rows name, and nowhere else in the block.
    if isinstance(getattr(module, "crossing", None), CrossingRow):
        return []
    cores = {row.where.split(".")[0] for row in getattr(module, "upstream_crossings", ())}

    # The module's own specials, unless a declared row is the module's
    # own; then its submodules, but for the upstream cores.
    found = [] if "" in cores else [(prefix, type(special).__name__)
                                    for special in module_tree.specials(module)
                                    if isinstance(special, CROSSING_SPECIALS)]
    for name, child in module_tree.children(module):
        if name in cores:
            continue
        if isinstance(child, CROSSING_MODULES):
            found.append((module_tree.place(prefix, name), type(child).__name__))
        else:
            found += bare_crossings(child, module_tree.place(prefix, name))
    return found


def check_domains(domains, rows, periods, reset_less=()):
    """Every clock domain has a period, and a reset made by a row of the
    list (a ResetCrossing, or an upstream core's, a PLL's reset among
    them). A domain built without a reset has none: the data port's front
    end's rfic_ddr (ARCH-132).

    domains:    the names of the design's clock domains.
    rows:       the crossings' list.
    periods:    domain name -> period in ns, as the build's script has
                them.
    reset_less: the names of the domains built without a reset.

    Returns a list of findings, as text; empty for a design that is right.
    """
    resets = Counter(row.cd_to for row in rows if row.kind == "reset")
    findings = [f"{name}: no period" for name in domains if name not in periods]
    findings += [f"{name}: no reset" for name in domains
                 if not resets[name] and name not in reset_less]
    findings += [f"{name}: {resets[name]} resets" for name in domains if resets[name] > 1]
    return findings


def bounded_pairs(rows):
    """The ordered pairs of domains that a value or a stream crosses, once
    each, sorted: a stream's in both directions (ARCH-031)."""
    pairs = set()
    for row in rows:
        if row.kind in CROSSING_BOUNDED:
            pairs.add((row.cd_from, row.cd_to))
            if row.kind == "stream":
                pairs.add((row.cd_to, row.cd_from))
    return sorted(pairs)


def bound_commands(rows, periods, clocks=None):
    """The bound of every pair of domains that a value or a stream crosses:
    a maximum delay of the data path and a bus skew, each the shorter of
    the two clocks' periods (CDC-002); and the bus skew of every value
    crossing of the shells, over its marked registers (mark_values), the
    shorter period and at most half the destination's. Pairs that only
    bits, pulses and resets cross get nothing: LiteX's false path into
    each first stage is all a bit needs.

    rows:    the crossings' list.
    periods: domain name -> period in ns.
    clocks:  domain name -> the Tcl expression of its clock, for a domain
             whose clock net does not keep its name `<domain>_clk` (a
             clock that enters at a pin is the pin group's clock); the
             others by CROSSING_CLOCK.

    Returns the Tcl commands, in the order of the pairs.
    """
    clocks = clocks or {}
    clock = lambda cd: clocks.get(cd, CROSSING_CLOCK.format(cd))
    commands = []

    # Each pair: the shorter period.
    for cd_from, cd_to in bounded_pairs(rows):
        if cd_from not in periods or cd_to not in periods:
            raise ValueError(f"no period for the pair {cd_from} -> {cd_to}")
        bound = min(periods[cd_from], periods[cd_to])
        source, sink = clock(cd_from), clock(cd_to)
        commands.append(f"set_max_delay -datapath_only -from {source} -to {sink} {bound:.3f}")
        commands.append(f"set_bus_skew -from {CROSSING_REGISTERS.format(source)} "
                        f"-to {CROSSING_FIRST_STAGES.format(sink)} {bound:.3f}")

    # Each value crossing of the shells: its own registers, its skew also
    # within its part of the destination's period. An upstream core's
    # value (LiteX's FreqMeter, a Gray count) needs no more than its pair's.
    for row in rows:
        if row.kind == "value" and not row.upstream:
            skew = min(periods[row.cd_from], periods[row.cd_to],
                       periods[row.cd_to] / CROSSING_VALUE_SKEW_DIVISOR)
            commands.append(
                f"set_bus_skew -from {CROSSING_VALUE_REGISTERS.format(clock(row.cd_from), row.where)} "
                f"-to {CROSSING_VALUE_REGISTERS.format(clock(row.cd_to), row.where)} {skew:.3f}")
    return commands
