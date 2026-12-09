#
# crossings.py: the list of all crossings of a design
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
# The top level's crossings: it uses the library's list and bound
# (bitqan/common/crossing_list.py) and writes neither again. It declares no
# row: the library's walk collects every shell, and a block that holds an
# upstream core declares the core's crossings as `upstream_crossings`.

from bitqan.common import module_tree
from bitqan.common.crossing_list import collect


def classes(module):
    """The names of the classes of a module and of every module below it."""
    found = {type(module).__name__}
    for _, child in module_tree.children(module):
        found |= classes(child)
    return found


class UpstreamMissing(ValueError):
    """A row of the crossings' list whose upstream class is not in the
    design."""


def rows_of(design):
    """The crossings' list of a design, every upstream row's class
    checked.

    design: the design's top module. Returns the list of CrossingRow;
    raises UpstreamMissing for a row whose upstream class is not in the
    design."""
    rows = collect(design)
    present = classes(design)
    for row in rows:
        if row.upstream and row.upstream not in present:
            raise UpstreamMissing(f"crossing at {row.where}: no {row.upstream} in the design")
    return rows
