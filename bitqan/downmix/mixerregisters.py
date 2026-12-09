#
# mixerregisters.py: one downmixer's registers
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
# One downmixer's three registers in the block `dmx`, MixerRegisters, at their
# places in the block, each downmixer rounded up to four words.

from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRStorage

from bitqan.common.reserved import CSRGap

# A downmixer's registers: the first downmixer's place behind the block's
# own four, a downmixer's stride (a power of two: its three registers and a
# free word, SCOPE-003) and its registers' offsets.
DMX_MIXER_PLACE = 4
DMX_DECIMATION_OFFSET = 0
DMX_FREQUENCY_OFFSET = 1
DMX_CHANNEL_OFFSET = 2
DMX_FREE_OFFSET = 3
DMX_MIXER_STRIDE = 4

# The widths of a downmixer's registers.
DMX_DECIMATION_BITS = 6
DMX_FREQUENCY_BITS = 10
DMX_CHANNEL_BITS = 1


class MixerRegisters(LiteXModule):
    """Downmixer n's three registers, added under the name `mixer<n>` so
    that they are `dmx_mixer<n>_decimation` and so on.

    Signals: the storages `decimation.storage`, `frequency.storage`,
    `channel.storage` (out, sys).
    Registers: decimation, frequency, channel.
    Clock domains: sys.

    n: the downmixer's number.
    """

    def __init__(self, n):
        """Builds the downmixer's registers; the argument is the class's.
        Their descriptions are every downmixer's alike, as an array of
        banks is described once (ARCH-043)."""
        base = DMX_MIXER_PLACE + DMX_MIXER_STRIDE * n
        self.decimation = CSRStorage(DMX_DECIMATION_BITS, n=base + DMX_DECIMATION_OFFSET,
                                     description="The downmixer's decimation: 4, 8, 16 or 32; "
                                                 "anything else: off.")
        self.frequency = CSRStorage(DMX_FREQUENCY_BITS, n=base + DMX_FREQUENCY_OFFSET,
                                    description="Its band's centre in steps of fs / 1024, two's "
                                                "complement, -512 to 511.")
        self.channel = CSRStorage(DMX_CHANNEL_BITS, n=base + DMX_CHANNEL_OFFSET,
                                  description="Its source: 0 RX1, 1 RX2.")
        self.free = CSRGap(DMX_MIXER_STRIDE - DMX_FREE_OFFSET, n=base + DMX_FREE_OFFSET)
