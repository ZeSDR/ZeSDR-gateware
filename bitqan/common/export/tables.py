#
# tables.py: the register export's register tables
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
# registers/BLOCK.md: each block's register table, which the block's
# page shows between its marker lines.

from pathlib import Path

from bitqan.common.export.rows import EXPORT_WORD_SIZE, text_of
from bitqan.common.generated import table_cell

# The tables' directory, below the tree's.
EXPORT_TABLES = Path("registers")


def cell(text):
    """A table cell's text: one line, a pipe escaped."""
    return table_cell(text_of(text))


def field_rows(block, row):
    """The table's rows of a register's fields: name, bits, a pulse, the
    reset value, the description with the named values."""
    lines = []
    for field in row.fields.fields:
        high = field.offset + field.size - 1
        bits = f"{high}:{field.offset}" if field.size > 1 else str(field.offset)
        values = "".join(f" `{value}`: {meaning}." for value, meaning in (field.values or []))
        lines.append(f"| `{block}_{row.name}_{field.name}` | | {bits} | {'pulse' if field.pulse else ''} | "
                     f"0x{field.reset.value:x} | {cell(text_of(field.description) + values)} |")
    return lines


def table(soc, block, region, rows, free):
    """registers/BLOCK.md: the block's rows in the order of their places,
    a row per field under its register, a run of free words as one row;
    and the block's constants."""
    lines = ["| Register | Place | Bits | Access | Reset | Description |", "|---|---|---|---|---|---|"]
    entries = [((row.origin - region.origin) // EXPORT_WORD_SIZE, row) for row in rows]

    # The free words, a run of them one entry.
    for place in sorted(free):
        if place - 1 not in free:
            last = place
            while last + 1 in free:
                last += 1
            entries.append((place, (place, last)))
    for place, entry in sorted(entries, key=lambda pair: pair[0]):
        if isinstance(entry, tuple):
            first, last = entry
            lines.append(f"| free | {first if first == last else f'{first} to {last}'} | | | | |")
            continue
        lines.append(f"| `{block}_{entry.name}` | {place} | {entry.size} | {entry.access} | "
                     f"0x{entry.reset:x} | {cell(entry.description)} |")
        if hasattr(entry, "fields"):
            lines += field_rows(block, entry)

    # The block's constants, by their names in soc.h.
    constants = [(f"{block}_{c.name}".upper(), c.constant) for name, c in soc.csr_bankarray.constants
                 if name == block]
    if constants:
        lines += ["", "| Constant | Value |", "|---|---|"]
        lines += [f"| `{name}` | {value} |" for name, value in constants]
    return "\n".join(lines) + "\n"


def files(soc, blocks):
    """The tables: {path: text}, a table per block that has a row.

    soc:    the finalised design.
    blocks: per block (LiteX's region, its rows, its free places).
    """
    return {EXPORT_TABLES / f"{name}.md": table(soc, name, region, rows, free)
            for name, (region, rows, free) in blocks.items() if rows}
