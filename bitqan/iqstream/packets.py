#
# packets.py: what is computed from the IQ stream's formats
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
# What is computed from the IQ stream's formats (ARCH-081): a packet's
# length and its words in the ring, a field's word, the free space as a
# header announces it. Built on the library's Python reader of format.py's
# descriptions; it imports neither Migen nor LiteX, so that the host's
# tools take it.

from bitqan.common.format import layout
from bitqan.common.format_reader import reader
from bitqan.iqstream.format import IQ

# The reader of the packet's format; the ring's is the gateware's.
IQ_READER = reader(IQ)

# The numbers of the descriptions that the computations take.
IQ_HEADER_SIZE = IQ_READER.header.size
IQ_SAMPLE_SIZE = IQ_READER.sample.size
IQ_FREE_UNIT = IQ_READER.constants["free_unit"]
IQ_FREE_KB_MORE = IQ_READER.values.free_kb.more
IQ_TYPE_SAMPLES = IQ_READER.types["iq_samples"]

# A word of the ring and of a payload, in bytes, and as the shift of a
# division by it; the packet's first word, which the ring does not keep.
IQ_WORD_SIZE = 4
IQ_WORD_SHIFT = IQ_WORD_SIZE.bit_length() - 1
IQ_RING_SKIPPED_SIZE = IQ_WORD_SIZE


def channel_count(channels):
    """The channels of a mask: the number of its bits that are set."""
    return bin(channels).count("1")


def packet_bytes(sets, channels):
    """A type 1 packet's bytes: the header and 3 bytes a sample.

    sets:     the packet's sample sets.
    channels: its mask, a bit per channel.
    """
    return IQ_HEADER_SIZE + IQ_SAMPLE_SIZE * sets * channel_count(channels)


def ring_words(sets, channels):
    """The words a type 1 packet takes in the ring: its bytes from the
    second word on, rounded up to a word."""
    return -(-(packet_bytes(sets, channels) - IQ_RING_SKIPPED_SIZE) // IQ_WORD_SIZE)


def word_field(fmt, name):
    """Where a header field of a format lies in words of IQ_WORD_SIZE
    bytes, lane 0 the lowest: (its word, its first bit in that word, its
    width). With little-endian numbers a field inside a word is a slice of
    it; a field wider than a word goes on in the words after it."""
    place = next(p for p in layout(fmt).header.places if p.field.name == name)
    return place.byte // IQ_WORD_SIZE, 8 * (place.byte % IQ_WORD_SIZE), place.field.bits


def free_kb(free_bytes):
    """A buffer's free bytes as a header announces them: in units of
    IQ_FREE_UNIT, at most IQ_FREE_KB_MORE."""
    return min(free_bytes // IQ_FREE_UNIT, IQ_FREE_KB_MORE)
