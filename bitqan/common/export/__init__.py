#
# __init__.py: the register export, the one tree of files a build hands on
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
# The library's register export: from a finalised design, the one tree of
# files that software reaches the registers by (SW-001, SCOPE-003,
# ARCH-043). A module makes each kind of file:
#
#   rows.py     the rows every file is made from, and their checks
#   checks.py   the checks of the design as a whole
#   banks.py    the arrays of register banks (SCOPE-003)
#   features.py the block `feature` and its check against the features
#               (ARCH-131)
#   c.py        include/generated/csr.h and soc.h, LiteX's;
#               include/generated/csr_blocks.h and include/system.h
#   data.py     csr.csv and csr.json, LiteX's
#   go.py       csr.go, for zesdr-server (ARCH-098)
#   dtsi.py     zesdr-csr.dtsi, the device tree's nodes and the names
#               of the PS's GPIO lines
#   tables.py   registers/BLOCK.md, each block's table for its page
#
# Every file is made, and so every check passed, before the first is
# written.

from pathlib import Path

from litex.soc.integration.export import MockCSRRegion

from bitqan.common.export import c, data, dtsi, go, tables
from bitqan.common.export.checks import check_design, check_pages
from bitqan.common.export.features import check_features
from bitqan.common.export.rows import EXPORT_WORD_BITS, block_rows


def tree(soc, blocks, gpio_lines, features=()):
    """Every file of the tree as text, after every check; the parameters
    are write()'s.

    Returns {path below the directory: text}. Raises ValueError for a
    failed check, naming the block and the register.
    """
    check_design(soc, blocks)

    # The rows of every block, and LiteX's regions made of them.
    regions, made = {}, {}
    for name, region in soc.csr_regions.items():
        if not isinstance(region.obj, list):
            regions[name] = MockCSRRegion(region.origin, region.obj, busword=EXPORT_WORD_BITS)
            continue
        rows, free = block_rows(soc, name, region)
        made[name] = (region, rows, free)
        regions[name] = MockCSRRegion(region.origin, rows, busword=EXPORT_WORD_BITS)
    check_pages(soc, blocks)
    check_features(soc, blocks, {name: rows for name, (_, rows, _) in made.items()}, features)

    # Each kind of file, made from the rows.
    users = [name for name in soc.csr_regions if blocks[name][0] == "user"]
    return {**tables.files(soc, made),
            **data.files(soc, regions),
            **c.files(soc, regions, users),
            **go.files(soc, users, {name: made[name][1] if name in made else [] for name in users},
                       features),
            **dtsi.files(soc, blocks, gpio_lines)}


def write(soc, directory, blocks, gpio_lines, features=()):
    """Writes the tree of a finalised design's register files.

    soc:       the finalised design, LiteX's SoC.
    directory: where the tree is written (build/gateware/ in a build).
    blocks:    who may open each block: per block name a pair (class,
               interrupt), the class "user", "driver" or "none", the
               interrupt the number of the driver's shared interrupt and
               None for every other block. The top level's table of
               places holds it; the export holds no table of block names.
    gpio_lines: the board's GpioLines: its GPIO controller's label and its
               lines' names, as the board wires them (ARCH-080, -113).
    features:  the features a build may leave out, every one, in the
               order of their bits: (name, bit of feature_present,
               register block or None, slot of its user), as the top
               level's table gives them (ARCH-131); empty for a design
               without the block `feature`.
    Raises ValueError for a failed check, naming the block and the
    register; then nothing is written.
    """
    texts = tree(soc, blocks, gpio_lines, features)
    for path, text in texts.items():
        target = Path(directory, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
