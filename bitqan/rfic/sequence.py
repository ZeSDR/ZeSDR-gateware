#
# sequence.py: the AD936x's test sequence, plain Python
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
# The sequence the AD936x's built-in self-test sends and Analog Devices'
# designs check. It is the chip's, not the project's, and keeps its form; it
# is no packet format and no header is generated from it. A channel carries
# one state of 16 bits in each sample:
#
#   the state s       16 bits, never 0
#   the sample's I    s, bits 15 to 4
#   the sample's Q    s, bits 11 to 0 reversed: Q's bit k is s's bit 11 - k
#   the next state    s shifted up by one; its new bit 0 the parity of s's
#                     bits 15 to 4, 2 and 1
#
# The generator starts channel 1 at 0x1D0F and channel 2 at 0x20C4. The
# test generator and the test checker take the sequence from here. This
# file imports neither Migen nor LiteX.

# The chip's sample: I and Q of 12 bits each, two's complement.
RFIC_SAMPLE_BITS = 12

# The state, and the bits whose parity is the next state's bit 0.
RFIC_SEQUENCE_STATE_BITS = 16
RFIC_SEQUENCE_PARITY = 0xfff6               # Bits 15 to 4, 2 and 1.

# The generator's start, channel 1's and channel 2's.
RFIC_SEQUENCE_STARTS = (0x1d0f, 0x20c4)

# The mask of a state, and the shift that cuts its I from it.
RFIC_SEQUENCE_STATE_MASK = (1 << RFIC_SEQUENCE_STATE_BITS) - 1
RFIC_SEQUENCE_I_SHIFT = RFIC_SEQUENCE_STATE_BITS - RFIC_SAMPLE_BITS


def next_state(state):
    """The state that follows a state.

    state: a state, 16 bits.
    Returns the next state, 16 bits."""
    parity = (state & RFIC_SEQUENCE_PARITY).bit_count() & 1
    return (state << 1 | parity) & RFIC_SEQUENCE_STATE_MASK
