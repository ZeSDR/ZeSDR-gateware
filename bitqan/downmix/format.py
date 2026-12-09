#
# format.py: the format dmx, the downmixed frames' packet, described once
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
# The description of the downmixers' packet, plain data for the library's
# Format: the gateware's header, the C header dmx_format.h, the Python reader
# and a document's table are made from it (FMT-001, ARCH-042). A packet is a
# UDP payload of slot 2, type 4 of the registry (ARCH-040): this header, then
# whole frames of samples. Every number of more than one byte has its least
# significant byte first (FMT-002, ARCH-041). What is computed from the format
# is in packets.py; this file imports the library's Format alone, so that the
# generator runs on Python's standard library (ARCH-081).
#
# A downmixer's four bits in `settings`: bits 2 to 0 its code (c, log2 of
# its decimation, code_min to log2 of frame_instants: 2 to 5; 0: off), bit
# 3 its channel (0 RX1, 1 RX2); downmixer 0 in bits 3 to 0. A frame is the
# 32 instants from a multiple of 32: in each instant that is a multiple of
# a downmixer's decimation that downmixer's sample, the lowest downmixer
# first.

from bitqan.common.format import Constant, Element, Field, Format

DMX = Format(
    name="dmx",
    summary="A packet of the downmixers' frames: a header, then whole frames of samples.",
    types=("dmx_frames",),
    fields=(
        Field("type", 16, "type", "4: dmx_frames."),
        Field("reserved", 16, "reserved"),
        Field("frames", 16, "uint", "The frames in the packet, 1 to 2 239."),
        Field("settings", 16, "uint", "The four downmixers' settings, four bits each, "
                                      "downmixer 0 in bits 3 to 0."),
        Field("counter", 64, "uint", "The time of the first frame's first instant: a "
                                     "multiple of 32."),
    ),
    elements=(
        Element("sample", "A downmixer's decimated sample.", (
            Field("i", 16, "int", "I, two's complement."),
            Field("q", 16, "int", "Q."),
        )),
    ),
    constants=(
        Constant("downmixers", 4, "Downmixers, and fields of four bits in `settings`."),
        Constant("frame_instants", 32, "Instants of a frame."),
        Constant("setting_bits", 4, "Bits a downmixer has in `settings`."),
        Constant("code_bits", 3, "The lowest of them: its code. The channel is the bit above."),
        Constant("code_min", 2, "The lowest code in use, a decimation of 4; the highest is a "
                                "frame's, log2 of frame_instants."),
    ),
)

FORMATS = (DMX,)
