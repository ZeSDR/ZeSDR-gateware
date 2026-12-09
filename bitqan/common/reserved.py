#
# reserved.py: free places in a register block, marked as such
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
# The library's CSRGap: places of a register block that hold no register of
# LiteX's bank, where SCOPE-003 allows them: the free words of a layout
# defined elsewhere (GEM's), the words that round a member of an array of
# register banks up to a power of two and those behind its last member
# built, and the places of a CounterBank's counts, which the bank answers
# itself. LiteX's CSRGap reserves the places and expands them into one bare
# register a word, which reads 0 and ignores a write. What the library adds:
#   - the place is required, and the words are named `reserved<place>`,
#     as LiteX names a place it fills by itself; LiteX's own default
#     (`reserved0`, `reserved1`, ...) gives two words of one block one
#     name;
#   - each word's name is marked as a gap's, so that the register export
#     leaves it out of every file (is_gap()).

from litex.soc.interconnect import csr

# The name LiteX gives a reserved word, its place behind it.
RESERVED_NAME = "reserved"


class GapName(str):
    """The name of a word of a gap: a str, marked as a gap's."""


class CSRGap(csr.CSRGap):
    """Free places of a register block: `count` words from place `n`.

    count: the words, at least 1.
    n:     the first word's place in the block, in bus words.

    Each word reads 0, ignores a write and is named `reserved<place>`; the
    register export finds it with is_gap() and writes it in no file.
    """

    def __init__(self, count, n):
        """Builds the gap; the parameters are the class's."""
        csr.CSRGap.__init__(self, count=count, name=RESERVED_NAME, n=n, name_start=n)

    def get_name(self, index):
        """The name of word `index` of the gap, marked as a gap's; LiteX
        names the bare register of the word with it."""
        return GapName(csr.CSRGap.get_name(self, index))


def is_gap(register):
    """Whether `register`, a register of a block as LiteX gathers it, is a
    word of a library CSRGap."""
    return isinstance(register.name, GapName)
