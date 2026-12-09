#
# table.py: Table, the oscillator's cos and sin for two downmixers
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
# The downmixers' table: the library's DualPortRom of 1 024 words of 36 bits,
# model.table()'s cos in bits 17 to 0 and sin in bits 35 to 18, read by two
# ports with the clock, each with a read enable, in one block RAM tile in every
# build; behind each port one register of 36 bits more without a reset and with
# no other load: the block RAM's output register (IF-002). Built twice: table 0
# serves downmixers 0 and 1, table 1 serves 2 and 3.

from litex.gen import LiteXModule

from bitqan.common.dual_port_rom import DualPortRom
from bitqan.downmix import model
from bitqan.downmix.tableport import TablePort
from bitqan.dsp import fixed

# A word: cos in the lower half, sin in the upper.
DMX_TABLE_WORD_BITS = 2 * fixed.COEF_BITS


def table_words():
    """The table's 1 024 words as the memory holds them: cos in bits 17 to
    0, sin in bits 35 to 18, each 18 bits two's complement."""
    return [fixed.table_word(c, s) for c, s in model.table()]


class Table(LiteXModule):
    """cos and sin of a phase, for two downmixers at once.

    Streams:  per port, `a` and `b` alike: `sink`, layout downmix.phase,
              never waits; `source`, layout downmix.wave, never waits, two
              clocks after its phase.
    Registers: none.
    Clock domains: one, `sys` (renamed by the block to the port's clock).
    """

    def __init__(self):
        """Builds the memory and its two ports."""
        # The memory, its contents from the model, and two ports read with
        # the clock, each with its read enable: one tile, not a copy per
        # port (DualPortRom).
        memory = DualPortRom(DMX_TABLE_WORD_BITS, model.PHASES, init=table_words())
        self.specials += memory
        self.a = TablePort(memory)
        self.b = TablePort(memory)
