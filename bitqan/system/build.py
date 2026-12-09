#
# build.py: Vivado's settings, the margin and the bitstream's settings of
# every build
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
# What this block puts into the build of any finalised LiteX design: the
# arguments of LiteX's Vivado toolchain, the margin of every clock
# (ARCH-061) before placement, and the bitstream's settings in front of
# write_bitstream.
#
# A clock is given as (name, kind, object): kind "net" for a clock domain,
# whose clock signal LiteX always calls <domain>_clk; kind "clock" for a
# domain on a pin's clock, by the clock's name (the net from a pin does not
# keep the domain's name through synthesis); kind "port" for a clock that
# enters at a pin and has no domain of the design (the 40 MHz reference).

# Vivado's settings, as the arguments of LiteX's Vivado toolchain: project
# mode, every directive LiteX's default, the sign-off reports, eight
# threads (COMP-004).
BUILD_THREADS = 8
BUILD_VIVADO = {
    "project_mode":                         True,
    "vivado_synth_directive":               "default",
    "vivado_opt_directive":                 "default",
    "vivado_place_directive":               "default",
    "vivado_post_place_phys_opt_directive": None,
    "vivado_route_directive":               "default",
    "vivado_post_route_phys_opt_directive": "default",
    "vivado_report_level":                  "signoff",
    "vivado_max_threads":                   BUILD_THREADS,
}
BUILD_COMPRESS = "set_property BITSTREAM.GENERAL.COMPRESS TRUE [current_design]"

# The margin: extra setup uncertainty from each clock to itself, so that the
# tool works towards it; hold and pulse width get none (ARCH-061).
BUILD_MARGIN_NS = 0.350


def domain_clock(domain, clock=None):
    """The clock of a clock domain of the design.

    domain: the domain's name.
    clock:  the name of the clock the domain runs on where it enters at a
            pin (its pin group's clock), or None.
    Returns (name, "net", net): LiteX calls a domain's clock <name>_clk,
    and the build keeps that net's name; or (name, "clock", clock)."""
    return (domain, "clock", clock) if clock else (domain, "net", f"{domain}_clk")


def port_clock(port):
    """A clock that enters at a pin and has no domain of the design.

    port: the port's name in the generated sources.
    Returns (port, "port", port)."""
    return (port, "port", port)


def clock_object(clock):
    """The Tcl expression of a clock, as Vivado finds it.

    clock: (name, kind, object), from domain_clock() or port_clock().
    Returns the expression that gives Vivado's clock object."""
    _, kind, name = clock
    if kind == "clock":
        return f"[get_clocks {name}]"
    getter = {"net": "get_nets", "port": "get_ports"}[kind]
    return f"[get_clocks -of_objects [{getter} {name}]]"


def margin_commands(clocks):
    """The margin of every clock, from the clock to itself (ARCH-061).

    clocks: the design's clocks, as (name, kind, object).
    Returns the commands, which run before placement, when the clocks
    exist."""
    return [f"set_clock_uncertainty -setup {BUILD_MARGIN_NS:.3f} "
            f"-from {clock_object(c)} -to {clock_object(c)}" for c in clocks]


def add_to_build(platform, clocks):
    """Put the margin and the bitstream's settings into a design's build.

    platform: the LiteX platform whose Vivado toolchain builds the design.
    clocks:   the design's clocks, as (name, kind, object).
    Returns nothing; the build's script then holds the commands. Vivado's
    settings are BUILD_VIVADO, the arguments of the build."""
    # ARCH-061: the margin, after synthesis and before placement.
    platform.toolchain.pre_placement_commands += margin_commands(clocks)

    # On the routed design, in front of write_bitstream: the bitstream
    # compressed.
    platform.toolchain.bitstream_commands += [BUILD_COMPRESS]
