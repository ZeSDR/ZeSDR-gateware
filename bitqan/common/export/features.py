#
# features.py: the block `feature` as the register export finds it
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
# The register export's part of what a build has (ARCH-131): the names of the
# top level's block `feature` as the export finds it, and the check of the
# design against the table of features the caller gives, so that csr.go can
# pair each block and each slot with its feature. The export chooses none of
# these names: they are the top level's, checked.

from bitqan.common.export.rows import refuse

# The block of the features, its two registers, and its constant, which
# LiteX names FEATURE_VERSION.
FEATURE_BLOCK = "feature"
FEATURE_PRESENT_REGISTER = "present"
FEATURE_VERSION_REGISTER = "version"
FEATURE_CONSTANT = f"{FEATURE_BLOCK}_{FEATURE_VERSION_REGISTER}".upper()


def check_features(soc, blocks, rows, features):
    """The design against the features, where any are given: the block
    `feature` of the class user, with its registers `version` and
    `present` and its constant; `present` a field of one bit for each
    feature, named as it, at its bit, and no other; every feature with a slot, and no two features of one register
    block or one slot. A register block a feature names that the design
    lacks is that feature left out.

    soc: the finalised design. blocks: the classes, as write() takes them.
    rows: {block: its rows}. features: write()'s.
    Raises ValueError, naming the block and the register."""
    if not features:
        return
    if blocks.get(FEATURE_BLOCK, (None,))[0] != "user" or FEATURE_BLOCK not in rows:
        raise refuse(FEATURE_BLOCK, "-", "the features' block, of the class user, is missing")
    registers = {row.name: row for row in rows[FEATURE_BLOCK]}
    for name in (FEATURE_VERSION_REGISTER, FEATURE_PRESENT_REGISTER):
        if name not in registers:
            raise refuse(FEATURE_BLOCK, name, "missing")
    if FEATURE_CONSTANT not in soc.constants:
        raise refuse(FEATURE_BLOCK, FEATURE_VERSION_REGISTER, f"the constant {FEATURE_CONSTANT} is missing")

    # A field of one bit a feature, at its bit, and nothing else.
    present = registers[FEATURE_PRESENT_REGISTER]
    fields = present.fields.fields if hasattr(present, "fields") else []
    found = [(f.name, f.offset, f.size) for f in fields]
    wanted = [(name, bit, 1) for name, bit, _, _ in features]
    if found != wanted:
        raise refuse(FEATURE_BLOCK, FEATURE_PRESENT_REGISTER, f"fields {found}, the features {wanted}")

    # Every feature with the slot of its user, which csr.go's table holds.
    without = [name for name, _, _, slot in features if not isinstance(slot, int)]
    if without:
        raise refuse(FEATURE_BLOCK, FEATURE_PRESENT_REGISTER, f"features without a slot: {without}")

    # Each register block and each slot of one feature at most. A feature
    # may have no register block; its slot it always has, as checked
    # above, so the filter drops only register blocks.
    for column, what in ((2, "register block"), (3, "slot")):
        values = [f[column] for f in features if f[column] is not None]
        twice = sorted({v for v in values if values.count(v) > 1}, key=str)
        if twice:
            raise refuse(FEATURE_BLOCK, FEATURE_PRESENT_REGISTER, f"two features of one {what}: {twice}")
