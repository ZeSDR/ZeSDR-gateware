#
# format.py: the IQ stream's formats, as plain data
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
# The IQ stream's three formats as plain data (FMT-001, ARCH-042,
# ARCH-081): `iq`, the
# packet on slot 1 and its bit-packed sample; `iq_record`, the head of a
# metadata record; `iq_ring`, a packet as the transmit ring stores it. The
# library's Format places every field and makes every number little-endian
# (FMT-002, ARCH-041); this module imports the library's description
# classes alone. What is computed from the formats is in packets.py.

from bitqan.common.format import Constant, Element, Field, Format, Value

IQ = Format(
    name="iq",
    summary="A packet of the IQ stream, either way: a header, then sample sets or records.",
    types=("iq_samples", "iq_records"),
    fields=(
        Field("type", 16, "type", "The packet's type: 1 sample sets, 2 metadata records."),
        Field("free_kb", 16, "uint",
              "What the sender of the packet can take, in units of free_unit bytes.",
              values=(Value("more", 0xffff, "That much or more: keep sending."),)),
        Field("sets", 16, "uint", "Sample sets in the packet; 0: the header alone."),
        Field("channels", 16, "uint",
              "A bit per channel in each set: bit 0 channel 1, bit 1 channel 2."),
        Field("counter", 64, "uint",
              "The time of the packet's first set: the count of the data port's time base."),
    ),
    elements=(
        Element("sample", "I and Q of one channel, packed as the radio chip delivers them.", (
            Field("i", 12, "int", "In phase, two's complement."),
            Field("q", 12, "int", "Quadrature, two's complement."),
        )),
    ),
    constants=(
        Constant("free_unit", 1024, "Bytes that a count of free_kb stands for."),
        Constant("channels_max", 2, "Channels a set can have."),
    ),
)

IQ_RECORD = Format(
    name="iq_record",
    summary="The head of a metadata record in a packet of type 2; its value follows.",
    fields=(
        Field("identifier", 16, "uint", "What the value is; a reader skips one it does not know."),
        Field("length", 16, "uint", "The value's bytes."),
    ),
    constants=(
        Constant("align", 4, "A record's value is padded with zeros to a multiple of this."),
    ),
)

IQ_RING = Format(
    name="iq_ring",
    summary="A packet in the transmit ring: a type 1 packet from its second word on.",
    fields=(
        Field("sets", 16, "uint", "As in the packet: its bytes 4 and 5."),
        Field("channels", 16, "uint", "Its bytes 6 and 7."),
        Field("counter", 64, "uint", "Its bytes 8 to 15: the lower word first."),
    ),
)

FORMATS = (IQ, IQ_RECORD, IQ_RING)
