#
# format_header.py: the gateware's header of a packet format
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
# The one function that turns a description of the library's Format into what
# LiteX's Packetizer and Depacketizer take: a packet.Header with each field at
# the place the layout gives, its bytes never swapped (FMT-002, ARCH-041). The
# streams' parameters are header(format).get_layout(). It is the one part of
# the formats that imports LiteX.

from litex.soc.interconnect.packet import Header, HeaderField

from bitqan.common.format import RESERVED, layout

# The names a stream already has, which a header field cannot take.
STREAM_NAMES = {"valid", "ready", "first", "last", "payload", "param", "data", "be", "error"}


def header(format):
    """The format's header for Packetizer and Depacketizer: every field
    that is not reserved, at its byte and shift, with its width; the
    header's size; the bytes in the description's order, never swapped.
    A reserved field has no parameter and is sent as 0.

    format: a Format of format.py.
    Returns a packet.Header. Raises ValueError for a description that
    fails its checks, or a field named as a stream's own signal.
    """
    lay = layout(format)
    fields = {}
    for place in lay.header.places:
        if place.field.kind == RESERVED:
            continue
        if place.field.name in STREAM_NAMES:
            raise ValueError(f"format {format.name}: the field {place.field.name!r} is a "
                             f"stream's own name")
        fields[place.field.name] = HeaderField(place.byte, place.shift, place.field.bits)
    return Header(fields, lay.header.size, swap_field_bytes=False)
