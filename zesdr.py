#!/usr/bin/env python3
#
# zesdr.py: ZeSDR's gateware: the one script that builds it, for the board
# it is named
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
# The top level's script, for every board: it makes the named board's
# Platform and the System, and runs the build's order of
# bitqan/system/flow.py on them, in build/<board>/litex. The board is
# always named (--platform); there is no default. Without --build it
# writes the sources, the constraints, Vivado's script and the export's
# tree, and Vivado never runs; with --build Vivado builds the bitstream.
# Results are files; what a person reads goes to standard error.
#
# --without NAME leaves a feature out, repeatable (ARCH-131): the build
# lands in its own directory,
# build/<board>/without-<names>/litex, and --directory prints that
# directory, below the repository, on standard output, and the names left
# out on a second line, for the Makefile: the form and the order have one
# source, features.py.
#
# Build:
#   ./zesdr.py --platform antsdr_e200 --build
#   ./zesdr.py --platform antsdr_e200 --without iq_stream

import argparse
import shutil
import sys
from pathlib import Path

from bitqan.common import export
from bitqan.common.pin_timing import PIN_CLOCK
from bitqan.common.sys_clock import SYS_CLK_FREQ
from bitqan.downmix.downmix import Downmix
from bitqan.gem.linux_mac import LinuxMac
from bitqan.iqstream.iqstream import IQStream
from bitqan.net.shared_path import SharedPath
from bitqan.phy.port import EthernetPort
from bitqan.rfic.dataport import DataPort
from bitqan.slots.udp_slots import UdpSlots
from bitqan.spectrum_engine.spectrum_engine import SpectrumEngine
from bitqan.system import features, places
from bitqan.system.flow import Refused, generate
from bitqan.system.system import System, place_problems
from boards import BOARDS, platform as board_platform
from arch.zynq7000.board import Board
from arch.zynq7000.clocks import CLOCKS_REFERENCE

# The build lands below the repository, wherever the script is called
# from, in the board's directory.
ROOT = Path(__file__).resolve().parent
BUILD_LITEX = "litex"

# The spectrum engine's FFT of 2^13 points, unless the build asks another:
# the one default of the size, which the Makefile passes on only when the
# user sets one.
SPECTRUM_FFT_SIZE = 13

# The pin groups whose clocks are the domains': RXC's period is eth_rx's
# and eth_tx's. DATA_CLK's group is the data port's, whose front end names
# the domain on DATA_CLK at its pin, rfic_ddr, and its domains' periods,
# rfic generated from it (ARCH-132).
PERIOD_GROUPS = {"eth_rx": "rgmii_rx", "eth_tx": "rgmii_rx"}
DATA_CLK_GROUP = "data_rx"

# The eight fabric blocks, each by its attribute in System.
BLOCKS = {
    "ethernet_port": EthernetPort, "shared_path": SharedPath, "linux_mac": LinuxMac,
    "udp_slots": UdpSlots, "data_port": DataPort, "iq_stream": IQStream,
    "spectrum_engine": SpectrumEngine, "downmixers": Downmix,
}


def build_directory(board, built):
    """A build's directory below the repository: build/<board>, and below
    it without-<names> for a build without features.

    board: the board's name. built: the features built."""
    return Path("build", board, features.directory(built))


def litex_directory(board, built):
    """Where a build's LiteX build lands: its directory's litex.

    board: the board's name. built: the features built."""
    return ROOT / build_directory(board, built) / BUILD_LITEX


def periods(platform, data_port):
    """Each clock's period in ns, for the bounds and the domains' check:
    the data port's domains as its front end times them.

    platform: the board's Platform. data_port: the System's data port."""
    groups = {g.name: g for g in platform.pin_groups}
    found = {"sys": 1e9 / SYS_CLK_FREQ, "idelay": 1e9 / platform.DELAY_CLK_FREQ,
             CLOCKS_REFERENCE: 1e9 / platform.CLK40_FREQ}
    found.update({d: groups[g].period for d, g in PERIOD_GROUPS.items()})
    found.update(data_port.periods)
    return found


def pin_clocks(data_port):
    """The domains whose clocks enter at a pin, each with its pin group's
    clock: eth_rx's RXC, and DATA_CLK's domain, the data port's front
    end's; eth_tx runs on its PLL.

    data_port: the System's data port."""
    found = {d: PIN_CLOCK.format(g) for d, g in PERIOD_GROUPS.items() if d != "eth_tx"}
    found[data_port.pin_domain] = PIN_CLOCK.format(DATA_CLK_GROUP)
    return found


def export_tree(design, directory):
    """The software's interface's export: its one tree, with the class of
    every register block built from the table of places and the table of
    the features, written anew, so that nothing an earlier export wrote
    and this one does not stays in it.

    design: the finalised System. directory: where its tree goes. The PS's
    GPIO lines' names are the board's, as its PS wires them (ARCH-080,
    -113)."""
    shutil.rmtree(directory, ignore_errors=True)
    missing = features.missing_register_blocks(design.features_built)
    export.write(design, str(directory), places.export_classes(missing),
                 design.board.interface.gpio_lines, features.export_table())


def arguments(argv):
    """The script's options."""
    parser = argparse.ArgumentParser(description="ZeSDR's gateware, for the board named.")
    parser.add_argument("--platform", required=True, choices=BOARDS,
                        help="The board to build for.")
    parser.add_argument("--build", action="store_true", help="Run Vivado.")
    parser.add_argument("--version", default="", help="The source's version, for the identifier.")
    parser.add_argument("--spectrum-fft-size", type=int, default=SPECTRUM_FFT_SIZE,
                        help="The spectrum engine's FFT of 2^N points.")
    parser.add_argument("--without", action="append", default=[], metavar="NAME",
                        help="Leave the feature NAME out, repeatable: one of "
                             f"{', '.join(features.FEATURE_NAMES)}. The build lands in "
                             "build/<board>/without-<names>.")
    parser.add_argument("--directory", action="store_true",
                        help="Print the build's directory for the board and the features "
                             "named, below the repository, and for a build without features "
                             "the names left out on a second line, and nothing else.")
    args = parser.parse_args(argv)

    # The features built, the names checked here, before anything is
    # written: a wrong one stops the script at its options.
    try:
        args.built = features.built(args.without)
    except ValueError as error:
        parser.error(str(error))
    return args


def main(argv=None, gate=None):
    """Build, as the options ask.

    argv: the options; the command line's when None.
    gate: None, or a function (platform, features built) giving the gate
          that flow.generate() takes.
    Returns the exit code."""
    args = arguments(argv)

    # The build's directory and the names left out, for the Makefile: no
    # platform made.
    if args.directory:
        print(build_directory(args.platform, args.built))
        left = " ".join(f.name for f in features.left_out(args.built))
        if left:
            print(left)
        return 0

    # 1. The platform.
    platform = board_platform(args.platform)()
    directory = litex_directory(args.platform, args.built)

    # 2. The system with its eight blocks, Absent in the place of one left
    # out; a version or an FFT size the system refuses is one line.
    try:
        design = System(platform, Board, args.version, args.spectrum_fft_size, BLOCKS,
                        args.built)
    except ValueError as error:
        print(f"zesdr: {args.platform}: {error}", file=sys.stderr)
        return 1

    # 3 to 10, the build's order.
    try:
        return generate(design, directory,
                        references=(CLOCKS_REFERENCE,),
                        pin_clocks=pin_clocks(design.fabric["data_port"]),
                        periods=periods(platform, design.fabric["data_port"]),
                        checks=[place_problems, lambda _: pin_problems(platform)],
                        vivado=args.build,
                        export=export_tree,
                        gate=gate(platform, args.built) if gate else None)
    except Refused as refused:
        print(f"zesdr: {args.platform}: refused before Vivado:\n{refused}", file=sys.stderr)
        return 1


def pin_problems(platform):
    """Every pin in exactly one group, as the platform checks it."""
    try:
        platform.check_pin_groups()
    except ValueError as error:
        return [str(error)]
    return []


if __name__ == "__main__":
    sys.exit(main())
