#
# pattern.py: the test payload's word for a number and a place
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
# The Test Stream's payload: its first four bytes are its number,
# least significant byte first (ARCH-041); byte k of the payload is the number
# plus k, modulo 256. So word 0 is the number as it is, and word i, for i of 1
# and more, holds b, b + 1, b + 2 and b + 3 in its lanes 0 to 3, each modulo
# 256, with b the number's lowest byte plus 4 i. The test source and the test
# check take the word from here, written once.

from migen import Cat, Mux

from bitqan.net.frame import NET_WORD_SIZE

# Bits of a byte, the unit of the pattern's arithmetic.
PATTERN_BYTE_BITS = 8


def pattern(number, place):
    """The test payload's word at a place, as logic.

    number: the payload's number, 32 bits, a Migen value.
    place:  the word's place in the payload, from 0, a Migen value.
    Returns the word, an expression of 32 bits."""
    # The lowest byte of word `place`: the number's plus four a word.
    base = (number[:PATTERN_BYTE_BITS] + place * NET_WORD_SIZE)[:PATTERN_BYTE_BITS]

    # Word 0 is the number; any other the four bytes from `base` up.
    lanes = [(base + lane)[:PATTERN_BYTE_BITS] for lane in range(NET_WORD_SIZE)]
    return Mux(place == 0, number, Cat(*lanes))
