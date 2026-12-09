#
# format.py: the test stream's payload, the Format net_test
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
# The description of the test stream's payload, plain data for the library's
# Format: the C header net_test_format.h, the Python reader and a document's
# table are made from it (FMT-001, ARCH-042). The payload has no type of the
# registry: its sender and its checker are of one build. Its number is
# little-endian, as every number of the project's own formats (FMT-002,
# ARCH-041). The body behind the number is no field: byte k of a payload is the
# number plus k, modulo 256, the rule that the gateware's pattern.py and
# packets.py each follow. What is computed from the format is in packets.py;
# this file imports the library's Format alone, so that the generator runs on
# Python's standard library (ARCH-081).

from bitqan.common.format import Field, Format

NET_TEST = Format(
    name="net_test",
    summary="The Test Stream's payload: its number, then bytes that count on from it.",
    fields=(
        Field("number", 32, "uint", "The payload's sequence number, from 0 when the stream "
                                    "starts. Byte k of the payload behind it is the number "
                                    "plus k, modulo 256."),
    ),
)

FORMATS = (NET_TEST,)
