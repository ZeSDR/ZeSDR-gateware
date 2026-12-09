#
# format.py: the spectrum datagram's description, plain data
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
# The one format the spectrum engine owns (REQ-SPE-003, FMT-002): a block of
# one spectrum's bins, a UDP payload of slot 3, its packet type
# `spectrum_block`. It is described once, here, as plain data in the
# library's schema (FMT-001, ARCH-042); the gateware's header, the C header,
# the Python readers and a document's table are made from it. Every number of
# more than one byte is little-endian by the library's one rule of placement
# (FMT-002, ARCH-041). What is computed from it is in packets.py (ARCH-081).

from bitqan.common.format import Constant, Element, Field, Format, Value

SPECTRUM = Format(
    name="spectrum",
    summary="A block of one spectrum's bins, with all that places it.",
    types=("spectrum_block",),
    fields=(
        Field("type", 16, "type", "spectrum_block, 3."),
        Field("width", 8, "uint", "Bits per bin: 8 or 16.",
              values=(Value("bits8", 8, "A bin is bits 15 to 8 of its value."),
                      Value("bits16", 16, "A bin is its 16-bit value."))),
        Field("fft_size", 8, "uint", "N: the spectrum has M = 2^N bins."),
        Field("band", 8, "uint", "The frame's band, 0 to 7."),
        Field("scale", 8, "uint", "The scale of the bins' values.",
              values=(Value("log2", 0, "log2 of the power in steps of 1/log2_steps."),
                      Value("linear", 1, "The magnitude, shifted right by `shift`."))),
        Field("shift", 8, "uint", "The linear scale's right shift, 0 to 63."),
        Field("reserved", 8, "reserved"),
        Field("sample_counter", 64, "uint",
              "The time of the frame's first sample: the time base's count."),
        Field("block_index", 8, "uint", "This datagram's block, 0 to block_count - 1."),
        Field("block_count", 8, "uint", "The spectrum's datagrams, 1 to 255."),
        Field("block_start", 16, "uint", "The first block's first bin."),
        Field("block_size", 16, "uint", "Bins in each block."),
        Field("reserved", 16, "reserved"),
        Field("sequence", 32, "uint",
              "The datagram's number: one more than the datagram the engine sent before, "
              "wrapping at 2^32, counted from the PL's start; a gap is a datagram lost after the engine."),
    ),
    elements=(
        Element("bin16", "A bin of 16 bits: its value.",
                (Field("value", 16, "uint", "The bin's 16-bit value."),)),
        Element("bin8", "A bin of 8 bits: bits 15 to 8 of its value.",
                (Field("value", 8, "uint", "Bits 15 to 8 of the bin's value."),)),
    ),
    constants=(
        Constant("block_count_max", 255, "The most datagrams a spectrum has."),
        Constant("shift_max", 63, "The largest shift of the linear scale."),
        Constant("fft_size_max", 14, "The largest N the engine is built with."),
        Constant("log2_steps", 1024, "The log2 scale's steps in one log2, at 16 bits."),
    ),
)

FORMATS = (SPECTRUM,)
