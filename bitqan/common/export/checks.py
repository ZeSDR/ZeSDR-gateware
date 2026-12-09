#
# checks.py: the register export's checks of the design as a whole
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
# What software relies on of the design as a whole, checked before any
# file is made: the bus word, the paging and the word order; every block
# classed; the pages of the blocks that user space may open apart from
# the others' (ARCH-051).

from bitqan.common.export.rows import (EXPORT_ORDERING, EXPORT_PAGE_SIZE, EXPORT_PAGING,
                                       EXPORT_WORD_BITS, refuse)

# Who may open a block; the names csr_blocks.h uses for itself.
EXPORT_CLASSES = ("user", "driver", "none")
EXPORT_TAKEN_NAMES = ("block", "user")


def check_design(soc, blocks):
    """What software relies on: the bus word, the paging and the word
    order (ARCH-055); every block of the design classed; no block
    named as csr_blocks.h names its own parts. Raises ValueError."""
    for setting, value, wanted in (("the bus word", soc.csr.data_width, EXPORT_WORD_BITS),
                                   ("the paging", soc.csr.paging, EXPORT_PAGING),
                                   ("the word order", soc.csr.ordering, EXPORT_ORDERING)):
        if value != wanted:
            raise refuse("-", "-", f"{setting} is {value}, not {wanted}")
    for name in soc.csr_regions:
        if name in EXPORT_TAKEN_NAMES:
            raise refuse(name, "-", "a block's name that csr_blocks.h takes for itself")
        if name not in blocks:
            raise refuse(name, "-", "the block has no class")
        kind, interrupt = blocks[name]
        if kind not in EXPORT_CLASSES:
            raise refuse(name, "-", f"the class {kind!r} is not one of {EXPORT_CLASSES}")
        if (kind == "driver") != isinstance(interrupt, int):
            raise refuse(name, "-", "the driver's block, and it alone, has an interrupt's number")


def check_pages(soc, blocks):
    """A block of the class driver or none shares no page of 4 KiB with
    one of the class user; the driver's block starts a page, and the
    place behind it is free (ARCH-051). Raises ValueError."""
    origins = {name: region.origin for name, region in soc.csr_regions.items()}
    user = {origin // EXPORT_PAGE_SIZE: name for name, origin in origins.items() if blocks[name][0] == "user"}
    for name, origin in origins.items():
        kind = blocks[name][0]
        if kind != "user" and origin // EXPORT_PAGE_SIZE in user:
            raise refuse(name, "-", f"shares its page with {user[origin // EXPORT_PAGE_SIZE]}, "
                                    f"which user space may open")
        if kind == "driver" and (origin % EXPORT_PAGE_SIZE or origin + EXPORT_PAGING in origins.values()):
            raise refuse(name, "-", "the driver's block does not have its page to itself")
