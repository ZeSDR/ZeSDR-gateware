#
# features.py: the features a build may leave out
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
# The top level's features, what a build may have, as plain data that the
# script, System, the build and the tests import; neither Migen nor LiteX. A
# feature left out is Absent in System's place of its block, or in the slots'
# place of its module, its register block's place stays empty and its slot
# keeps its number, off (ARCH-131, SCOPE-003). The order is the bits' of
# feature_present: a new feature is appended with the next bit, and no entry is
# ever renumbered; a feature removed from the design leaves its bit to
# FEATURE_RETIRED, never to another feature.

from typing import NamedTuple

from bitqan.slots.roles import SLOT_DOWNMIX, SLOT_IQ, SLOT_SPECTRUM, SLOT_TEST

# The layout of the register block `feature`, the version's one source;
# the width of feature_present, which a new feature leaves as it is.
FEATURE_VERSION = 1
FEATURE_PRESENT_BITS = 32

# The build's directory below the board's, for a build without features:
# the prefix, then the names left out joined by the separator.
FEATURE_WITHOUT = "without-"
FEATURE_SEPARATOR = "-"


class Feature(NamedTuple):
    """One feature a build may leave out.

    name:           its name, of --without and of its field of
                    feature_present.
    bit:            its bit of feature_present.
    block:          the design block it is, or is inside (udp_slots).
    register_block: its register block.
    slot:           the slot of its user, by its role's number."""
    name: str
    bit: int
    block: str
    register_block: str
    slot: int


FEATURES = (
    Feature("iq_stream", 0, "iq_stream", "iq", SLOT_IQ),
    Feature("spectrum_engine", 1, "spectrum_engine", "spectrum_engine", SLOT_SPECTRUM),
    Feature("downmixers", 2, "downmixers", "dmx", SLOT_DOWNMIX),
    Feature("net_test", 4, "udp_slots", "net_test", SLOT_TEST),
)
FEATURE_NAMES = tuple(f.name for f in FEATURES)

# The bits once a feature's, by bit, with the name the feature had: no
# field, read 0 in every build, and never given to another feature
# (ARCH-131). Bit 3 was Etherbone's, the registers over the network.
FEATURE_RETIRED = {3: "etherbone"}

# The table's own rule: every feature at a bit of its own, none at a
# retired one.
if (len({f.bit for f in FEATURES}) != len(FEATURES)
        or any(f.bit in FEATURE_RETIRED for f in FEATURES)):
    raise ValueError(f"FEATURES: a bit twice, or a retired one ({FEATURE_RETIRED})")


def named(names):
    """Features by name, checked, in the table's order.

    names: names of features, in any order.
    Returns them in the table's order. A ValueError for a name no feature
    has, or one given twice, naming the features."""
    for name in names:
        if name not in FEATURE_NAMES:
            raise ValueError(f"no feature {name!r}: the features are {', '.join(FEATURE_NAMES)}")
        if list(names).count(name) > 1:
            raise ValueError(f"the feature {name} named twice: the features are "
                             f"{', '.join(FEATURE_NAMES)}")
    return tuple(name for name in FEATURE_NAMES if name in names)


def built(without=()):
    """The features built: every feature but those left out, in the
    table's order.

    without: the names left out, in any order, checked as named() checks.
    Returns the names built."""
    left = named(without)
    return tuple(name for name in FEATURE_NAMES if name not in left)


def left_out(features):
    """The features a build leaves out, in the table's order.

    features: the names built. Returns the rows of the others."""
    return tuple(f for f in FEATURES if f.name not in features)


def directory(features):
    """The build's directory below the board's: '' for a build with every
    feature, else FEATURE_WITHOUT and the names left out, in the table's
    order, joined by FEATURE_SEPARATOR (without-iq_stream-net_test).

    features: the names built."""
    names = [f.name for f in left_out(features)]
    return FEATURE_WITHOUT + FEATURE_SEPARATOR.join(names) if names else ""


def absent_blocks(features):
    """The design blocks Absent stands for in System: those of the
    features left out that are a block of their own.

    features: the names built. Returns the blocks' names."""
    return tuple(f.block for f in left_out(features) if f.block == f.name)


def users(features):
    """The slots whose user is built, by their roles' numbers, which
    System gives the UDP slots as `users`.

    features: the names built. Returns the numbers, in order."""
    return tuple(sorted(f.slot for f in FEATURES if f.name in features))


def missing_register_blocks(features):
    """The register blocks not built: those of the features left out.

    features: the names built. Returns the names."""
    return tuple(f.register_block for f in left_out(features))


def export_table():
    """The table as the register export takes it: every feature, in the
    order of the bits, as (name, bit, register block, slot)."""
    return tuple((f.name, f.bit, f.register_block, f.slot) for f in FEATURES)
