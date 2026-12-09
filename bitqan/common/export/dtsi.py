#
# dtsi.py: the register export's device tree nodes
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
# zesdr-csr.dtsi: the register blocks' nodes in the device tree, which
# UIO and the GEM's driver take, and the names of the PS's GPIO lines,
# by which software finds a line (ARCH-113).

from pathlib import Path

from bitqan.common.export.rows import EXPORT_PAGE_SIZE, EXPORT_PAGING, EXPORT_WRITTEN, node_of
from bitqan.common.generated import banner

# The names other files rely on: the device tree's file, the label of the
# bus node it is included in, the compatible string of a block's node.
DTSI_NAME = "zesdr-csr.dtsi"
BUS_LABEL = "zesdr"
COMPATIBLE = "bitqan,zesdr-csr"

# The driver's node: an Ethernet controller by the device tree's generic
# names (the GEM's driver, macb), its interrupt one of the GIC's shared
# ones, high while it is asserted.
EXPORT_DRIVER_NODE = "ethernet"
EXPORT_GIC_SPI = 0
EXPORT_IRQ_LEVEL_HIGH = 4

# How many of the GPIO lines' names a line of the property holds.
EXPORT_LINE_NAMES_PER_LINE = 8


def dtsi_text(soc, blocks, gpio_lines):
    """zesdr-csr.dtsi: inside the bus node, a node per block of the class
    user, at its address, a place long, with the compatible string that
    UIO is loaded for; and the driver's node with its label, a page long,
    with its interrupt and nothing else, which the board's device tree
    completes behind its include; then the names of the GPIO lines that
    `gpio_lines` gives, on its controller's label (line_names)."""
    text = banner(DTSI_NAME, "the register blocks' nodes in the device tree", EXPORT_WRITTEN +
                  f" Included in the bus node labelled {BUS_LABEL}.", " *")
    nodes = []
    for name, region in soc.csr_regions.items():
        kind, interrupt = blocks[name]
        if kind == "driver":
            nodes.append(f"\t{name}: {EXPORT_DRIVER_NODE}@{region.origin:x} {{\n"
                         f"\t\treg = <0x{region.origin:x} 0x{EXPORT_PAGE_SIZE:x}>;\n"
                         f"\t\tinterrupts = <{EXPORT_GIC_SPI} {interrupt} {EXPORT_IRQ_LEVEL_HIGH}>;\n\t}};\n")
        elif kind == "user":
            nodes.append(f"\t{node_of(name)}@{region.origin:x} {{\n"
                         f"\t\tcompatible = \"{COMPATIBLE}\";\n"
                         f"\t\treg = <0x{region.origin:x} 0x{EXPORT_PAGING:x}>;\n\t}};\n")
    return (text + f"\n&{BUS_LABEL} {{\n" + "\n".join(nodes) + "};\n\n" +
            f"&{gpio_lines.label} {{\n\tgpio-line-names =\n" + line_names(gpio_lines.names) +
            ";\n};\n")


def line_names(names):
    """gpio-line-names' value (ARCH-113): the GPIO lines' names in
    Linux's order, as the board gives them, so that software finds a line
    by its name (rst_n) and writes no number. Returns the property's value,
    its strings a few to a line."""
    rows = [names[i:i + EXPORT_LINE_NAMES_PER_LINE]
            for i in range(0, len(names), EXPORT_LINE_NAMES_PER_LINE)]
    return ",\n".join("\t\t" + ", ".join(f'"{n}"' for n in row) for row in rows)


def files(soc, blocks, gpio_lines):
    """zesdr-csr.dtsi: {path: text}; the parameters are dtsi_text()'s."""
    return {Path(DTSI_NAME): dtsi_text(soc, blocks, gpio_lines)}
