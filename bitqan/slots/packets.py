#
# packets.py: a test payload made and read, in plain Python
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
# Plain Python on the description in format.py (ARCH-081): a test payload made
# from its number and its length, and read back. It is the reference of the
# test source and the test check in the tests, and the host tests' maker and
# reader of test payloads. It needs Python's standard library alone.

from bitqan.common.format_reader import reader
from bitqan.slots.format import NET_TEST

# The format's reader, and the size of its header: the number, which is
# also the fewest bytes of a payload. The number's width, which the test
# stream's ticket carries.
NET_TEST_READER = reader(NET_TEST)
NET_TEST_HEADER_SIZE = NET_TEST_READER.header.size
NET_TEST_NUMBER_BITS = {field.name: field.bits for field in NET_TEST.fields}["number"]

# A byte's values: the body counts modulo this.
NET_TEST_BYTE_VALUES = 256


def payload(number, length):
    """A test payload's bytes.

    number: its sequence number, 0 to 2^32 - 1.
    length: its bytes; under NET_TEST_HEADER_SIZE counts as that, as the
            test source counts it.
    Returns the payload: the number, least significant byte first, then
    byte k the number plus k, modulo 256."""
    length = max(length, NET_TEST_HEADER_SIZE)
    body = bytes((number + k) % NET_TEST_BYTE_VALUES
                 for k in range(NET_TEST_HEADER_SIZE, length))
    return NET_TEST_READER.header.pack(number=number) + body


def number(data):
    """The number of a test payload that is whole and right.

    data: the payload's bytes.
    Returns its number, or None for fewer bytes than the number or a byte
    of the body that is not the number plus its place."""
    head = NET_TEST_READER.header.unpack(data)
    if head is None or data != payload(head["number"], len(data)):
        return None
    return head["number"]
