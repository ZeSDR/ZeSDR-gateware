#
# banks.py: the register export's arrays of register banks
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
# An array of identical register banks (SCOPE-003: the UDP slots, the
# downmixers), found in a block's rows by its layout and checked, for the
# files that show it as one (ARCH-043: csr.go's array of a bank's type).

import re

from bitqan.common.export.rows import EXPORT_WORD_SIZE, refuse, text_of

# A register of an array of banks (SCOPE-003), by its name in its block:
# the bank's word (none for the slots', slot_<n>_port), its number, then
# the register's name in the bank. A bank without a word is a member.
EXPORT_BANK_NAME = re.compile(r"([a-z]*)(\d+)_(\w+)\Z")
EXPORT_BANK_MEMBER = "member"


def layout(soc, block, rows):
    """A block's registers as an array's files see them, in the order of
    the rows: each
    register of the block's own, and each array of banks (SCOPE-003) where
    its first register is.

    Returns [("register", row)] and [("banks", word, count, stride, the
    first bank's [(name in the bank, row)])], word "" for a bank whose
    names carry none. Raises ValueError for an array that array()
    refuses.
    """
    # The rows, each array's grouped by bank.
    items, arrays = [], {}
    for row in rows:
        match = EXPORT_BANK_NAME.match(row.name)
        if not match:
            items.append(("register", row))
            continue
        word, n, name = match.group(1), int(match.group(2)), match.group(3)
        if word not in arrays:
            arrays[word] = {}
            items.append(("banks", word))
        arrays[word].setdefault(n, []).append((name, row))

    # Each array checked, with its count and stride.
    return [item if item[0] == "register" else ("banks", item[1], *array(soc, block, item[1], arrays[item[1]]))
            for item in items]


def array(soc, block, word, banks):
    """An array of banks checked: numbered from 0; every bank the same
    registers, at the same offsets from its start, of the same width,
    access and fields as the first, described alike, as the bank's type
    takes the first's descriptions for all (ARCH-043); one stride from bank
    to bank, a power
    of two words that holds a bank (SCOPE-003); as many banks as the
    block's constant <BLOCK>_COUNT where it has one.

    block, word: the block's name and the banks' word ("" for none).
    banks:       {number: [(name in the bank, row)]}.
    Returns (count, stride in bytes, the first bank's registers). Raises
    ValueError for an array that fails a check.
    """
    where = f"{word}<n>_*"
    numbers = sorted(banks)
    if numbers != list(range(len(numbers))):
        raise refuse(block, where, f"banks {numbers}, not numbered from 0")

    # The first bank's start and extent; the stride, measured or, for one
    # bank, its extent rounded up to a power of two words.
    first, start = banks[0], banks[0][0][1].origin
    extent = max(row.origin + row.words * EXPORT_WORD_SIZE for _, row in first) - start
    stride = banks[1][0][1].origin - start if len(numbers) > 1 else \
        EXPORT_WORD_SIZE << max(0, (extent // EXPORT_WORD_SIZE - 1).bit_length())
    words = stride // EXPORT_WORD_SIZE
    if stride % EXPORT_WORD_SIZE or words <= 0 or words & (words - 1) or stride < extent:
        raise refuse(block, where, f"a stride of {stride} bytes, not a power of two words that holds a bank")

    # Every bank shaped as the first, at its stride.
    def shape(registers, base):
        """A bank's registers: name, offset, width, access and fields."""
        return [(name, row.origin - base, row.size, row.access,
                 [(f.name, f.offset, f.size) for f in getattr(getattr(row, "fields", None), "fields", [])])
                for name, row in registers]
    def texts(registers):
        """A bank's descriptions: each register's and its fields'."""
        return [(text_of(row.description), [text_of(f.description) for f in
                                            getattr(getattr(row, "fields", None), "fields", [])])
                for _, row in registers]
    for n in numbers:
        if shape(banks[n], start + n * stride) != shape(first, start):
            raise refuse(block, where, f"bank {n} not shaped as bank 0 at a stride of {stride} bytes")
        if texts(banks[n]) != texts(first):
            raise refuse(block, where, f"bank {n} described otherwise than bank 0")
    count_constant = soc.constants.get(f"{block.upper()}_COUNT")
    if count_constant is not None and len(numbers) != count_constant:
        raise refuse(block, where, f"{len(numbers)} banks, not the block's count {count_constant}")
    return len(numbers), stride, first
