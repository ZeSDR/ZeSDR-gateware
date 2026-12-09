#
# packet_types.py: the one registry of packet types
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
# The one table of packet types for every format the project defines
# (FMT-002, ARCH-040): a number means one thing on every slot. It is
# plain data and imports nothing; format.py checks it whenever a
# description is laid out. A new type takes the next number; a number is
# never used again for another meaning.

# The registry: (number, name, meaning). 0 is never sent on a wire.
TYPES = (
    (0, "none", "Never sent on a wire: free for a stand-in's own messages."),
    (1, "iq_samples", "IQ samples, both ways."),
    (2, "iq_records", "Metadata records of the IQ stream."),
    (3, "spectrum_block", "A block of a spectrum's bins."),
    (4, "dmx_frames", "Frames of the downmixers' samples."),
)
