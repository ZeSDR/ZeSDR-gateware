#
# rows.py: the register space as every file of the export sees it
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
# The rows. Each block's registers are first made into one list of rows,
# a register as software sees it, each with its own address; every file
# is written from the rows. A word of the library's CSRGap is no row,
# and a count of a CounterBank is a read-only row of one word that
# LiteX's own collection does not see. LiteX's export functions take the
# rows as they take a map that was imported (their MockCSR in a
# MockCSRRegion) and place nothing themselves.
#
# The addresses. A row's address is the one LiteX's bank gives it: the
# block's registers one after the other, each as many words as it is
# wide, in the order of LiteX's layout. LiteX's place `n` counts
# registers, not words: behind a register of two words every place is
# one word further on than its `n`.

import re

from litex.soc.integration.export import MockCSR
from litex.soc.interconnect.csr import CSR, CSRStatus, CSRStorage

from bitqan.common.counter_bank import counter_banks
from bitqan.common.raw_csr import RawCSR
from bitqan.common.reserved import RESERVED_NAME, is_gap

# What software relies on: a bus word of 32 bits, a place of 0x800 bytes,
# a wider register's lower word first (ARCH-055); a word's bytes.
EXPORT_WORD_BITS = 32
EXPORT_WORD_SIZE = 4
EXPORT_PAGING = 0x800
EXPORT_ORDERING = "little"

# A page of the processor's memory map: what Linux maps a device by
# (ARCH-051).
EXPORT_PAGE_SIZE = 0x1000

# What each file of the export's own says of itself, and what LiteX's files
# say in place of LiteX's own banner, which holds the time of the build and
# the revision of whatever checkout the build ran in (TIME-002).
EXPORT_WRITTEN = "Written by the register export of ZeSDR for one build of the gateware; not to be edited."
EXPORT_WRITTEN_LITEX = ("Written by LiteX's export functions for the register export of ZeSDR, for "
                        "one build of the gateware; not to be edited.")

# A register's name that only a gap may have.
EXPORT_GAP_NAME = re.compile(rf"{RESERVED_NAME}\d+\Z")


class Row(MockCSR):
    """A register as software sees it: one row of every file.

    name:        its name in the block, without the block's.
    address:     its address on the bus.
    bits:        its width.
    access:      "rw", "ro", "strobe" or "raw", for the block's table;
                 LiteX's files know "ro" and "rw" alone.
    reset:       its value after reset.
    description: its text.
    fields:      LiteX's CSRFieldAggregate of its fields, or None.

    LiteX's export functions take it as an imported register (MockCSR):
    `origin` is its address, `read_only` its type; `fields` is present
    only where it has fields, as LiteX's functions ask.
    """

    def __init__(self, name, address, bits, access, reset, description, fields=None):
        """Makes the row; the parameters are the class's."""
        words = (bits + EXPORT_WORD_BITS - 1) // EXPORT_WORD_BITS
        MockCSR.__init__(self, name, words, "ro" if access == "ro" else "rw",
                         busword=EXPORT_WORD_BITS, origin=address)
        self.size = bits
        self.words = words
        self.access = access
        self.reset = reset
        self.description = description
        if fields is not None:
            self.fields = fields


class ExportRefused(ValueError):
    """A check of the export that failed: the design is refused, not the
    export's code."""


def refuse(block, register, problem):
    """The error of a failed check: it names the block and the register."""
    return ExportRefused(f"export: block {block}, register {register}: {problem}")


def text_of(description):
    """A description as one line."""
    return " ".join(str(description or "").split())


def register_row(block, register, address):
    """The row of one register of LiteX's region, or None for a word of a
    gap.

    block:    the block's name.
    register: the register as LiteX's region holds it.
    address:  its address.
    Raises ValueError for a bare CSR, which is described nowhere.
    """
    if is_gap(register):
        return None
    fields = getattr(register, "fields", None)
    if isinstance(register, RawCSR):
        return Row(register.name, address, register.size, register.access, register.reset,
                   register.description, fields)
    if isinstance(register, CSRStorage):
        return Row(register.name, address, register.size, "rw", register.storage.reset.value,
                   register.description, fields)
    if isinstance(register, CSRStatus):
        return Row(register.name, address, register.size, "ro" if register.read_only else "rw",
                   register.status.reset.value, register.description, fields)
    if isinstance(register, CSR):
        raise refuse(block, register.name, "a bare CSR, neither a gap nor a RawCSR: a register is described")
    raise refuse(block, register.name, f"a register of the unknown class {type(register).__name__}")


def block_rows(soc, block, region):
    """A block's rows in the order of their addresses, checked: every row
    and every field described, no name `reserved` with digits behind it,
    no two rows of one name, and no word that two rows take: a bank's
    count on a word of a register, its first or a later one, is refused.

    soc:    the finalised design.
    block:  the block's name.
    region: LiteX's region of the block.
    Returns (the rows, the places of the gap's words that no row takes).
    """
    rows, gaps, address = [], set(), region.origin
    for register in region.obj:
        row = register_row(block, register, address)
        words = (register.size + EXPORT_WORD_BITS - 1) // EXPORT_WORD_BITS
        if row is None:
            gaps |= {(address - region.origin) // EXPORT_WORD_SIZE + word for word in range(words)}
        else:
            rows.append(row)
        address += EXPORT_WORD_SIZE * words

    # A bank's counts: read-only rows of one word at their places, in a
    # gap or behind the block's registers (checked below with every row).
    for bank in counter_banks(getattr(soc, block, None)):
        rows += [Row(name, region.origin + EXPORT_WORD_SIZE * place, EXPORT_WORD_BITS, "ro", 0, description)
                 for name, description, place in bank.registers]
    rows.sort(key=lambda row: row.origin)

    # Every row checked.
    for row in rows:
        if not text_of(row.description):
            raise refuse(block, row.name, "no description")
        fields = row.fields.fields if hasattr(row, "fields") else []
        for field in fields:
            if not text_of(field.description):
                raise refuse(block, row.name, f"the field {field.name} has no description")
        if EXPORT_GAP_NAME.match(row.name):
            raise refuse(block, row.name, "the name of a gap's word")
    names = [row.name for row in rows]
    words = [(row.origin - region.origin) // EXPORT_WORD_SIZE + word for row in rows for word in range(row.words)]
    for row in rows:
        if names.count(row.name) > 1:
            raise refuse(block, row.name, "two registers of one name")
        first = (row.origin - region.origin) // EXPORT_WORD_SIZE
        if any(words.count(first + word) > 1 for word in range(row.words)):
            raise refuse(block, row.name, "a word that two registers take")
    return rows, gaps - set(words)


def node_of(name):
    """A block's node in the device tree: its name with hyphens."""
    return name.replace("_", "-")
