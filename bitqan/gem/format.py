#
# format.py: the descriptors of GEM's two rings in Linux's memory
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
# The one description of GEM's descriptors (FMT-001, ARCH-042), plain data.
# They are GEM's, fixed by Linux's macb driver: two words of 32 bits each,
# little-endian, the address word then the control word, 8 bytes a descriptor;
# the library's one rule of placement lays them out as GEM has them (FMT-002).
# A transmit descriptor has two views, a frame's first and its later ones,
# which differ in bits 29 to 16 of the control word. No format is sent as a
# packet type.

from bitqan.common.format import Field, Format, Value

# gem_rx_descriptor: a receive ring's descriptor; the one with `wrap` is
# the ring's last.
gem_rx_descriptor = Format(
    name="gem_rx_descriptor",
    summary="A descriptor of the receive ring: a buffer, and the frame the block wrote into it.",
    fields=(
        Field("used", 1, "uint", "1: the buffer holds a frame, the descriptor is Linux's; "
              "0: it is the block's to fill."),
        Field("wrap", 1, "uint", "The ring's last descriptor."),
        Field("address", 30, "uint", "The buffer's address, divided by 4."),
        Field("length", 14, "uint", "The frame's bytes, without check sequence."),
        Field("start", 1, "uint", "The buffer holds a frame's start: always 1."),
        Field("end", 1, "uint", "The buffer holds a frame's end: always 1."),
        Field("reserved", 6, "reserved"),
        Field("csum", 2, "uint", "What the checksum check found.", values=(
            Value("none", 0, "Nothing verified."),
            Value("tcp", 2, "TCP, both checksums right."),
            Value("udp", 3, "UDP, both checksums right."),
        )),
        Field("reserved", 8, "reserved"),
    ))

# gem_tx_descriptor: a transmit ring's descriptor, the first of a frame.
gem_tx_descriptor = Format(
    name="gem_tx_descriptor",
    summary="A descriptor of the transmit ring, the first of a frame: a buffer and the frame's "
            "settings.",
    fields=(
        Field("address", 32, "uint", "The buffer's address, any byte."),
        Field("length", 14, "uint", "The buffer's bytes."),
        Field("reserved", 1, "reserved"),
        Field("last", 1, "uint", "The frame's last buffer."),
        Field("no_crc", 1, "uint", "The frame is finished: padded, its check sequence in its "
              "last four bytes."),
        Field("type", 2, "uint", "The segmentation type.", values=(
            Value("frame", 0, "A frame."),
            Value("tcp", 2, "A TCP segmentation job."),
        )),
        Field("sequence_source", 1, "uint", "Not used: the driver writes 0."),
        Field("reserved", 10, "reserved"),
        Field("wrap", 1, "uint", "The ring's last descriptor."),
        Field("used", 1, "uint", "1: the ring ends here; the block sets it in a frame it has "
              "taken."),
    ))

# gem_tx_descriptor_next: a transmit ring's descriptor behind a frame's
# first.
gem_tx_descriptor_next = Format(
    name="gem_tx_descriptor_next",
    summary="A descriptor of the transmit ring behind a frame's first: a buffer, and a job's "
            "segment size.",
    fields=(
        Field("address", 32, "uint", "The buffer's address, any byte."),
        Field("length", 14, "uint", "The buffer's bytes."),
        Field("reserved", 1, "reserved"),
        Field("last", 1, "uint", "The frame's last buffer."),
        Field("mss", 14, "uint", "A job's payload bytes per segment; read from the second."),
        Field("wrap", 1, "uint", "The ring's last descriptor."),
        Field("used", 1, "uint", "Written 0 by the driver in a frame."),
    ))

FORMATS = (gem_rx_descriptor, gem_tx_descriptor, gem_tx_descriptor_next)
