#
# off_hold.py: OffHold, a slot's off held long enough to cross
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
# A radio slot's `set` held low after it falls (ARCH-122): an off that software
# ends at once still lasts long enough for the slowest port clock to take it,
# so that every user of the samples meets it at a word of its own.

from migen import If, Signal
from litex.gen import LiteXModule

# Clocks of the port within which every user of the samples meets one of its
# words: the port offers a word at least every three of its clocks, and its
# synchroniser may take either value in the clock at each end of a level.
SLOT_OFF_PORT_CLOCKS = 5


def slot_off_clocks(slowest_clock_sys):
    """The clocks of sys for which a cleared `set` is held low in front of
    its crossing, whatever software writes meanwhile, so that a short off
    reaches every user of the samples (ARCH-122): SLOT_OFF_PORT_CLOCKS
    clocks of the slowest port (ARCH-029).

    slowest_clock_sys: a clock of the slowest port in clocks of sys, the
    data port's figure. Returns an int."""
    return SLOT_OFF_PORT_CLOCKS * slowest_clock_sys


class OffHold(LiteXModule):
    """A slot's `set` with every off held for slot_off_clocks() (ARCH-122).

    Parameters:
      slowest_clock_sys  a clock of the slowest port in clocks of sys, the
                         data port's figure.
    Signals:
      i  in, a slot's `set`, a register of SlotRegisters.
      o  out, a register, low after reset: `i` one clock late, but once
         it falls it stays low for slot_off_clocks() clocks, whatever `i`
         does meanwhile, and as long as `i` is low. It feeds a
         BitCrossing's source register with no logic between (CDC-002).
    Clock domain: sys.
    """

    def __init__(self, slowest_clock_sys):
        """Builds the hold; the parameter is the class's."""
        self.i = Signal()
        self.o = Signal()
        off = slot_off_clocks(slowest_clock_sys)
        wait = Signal(max=off)

        # The held set's fall starts the wait; it is high only while the
        # slot is set and no wait runs, so a fall always finds it at 0.
        self.sync += [
            If(self.o & ~self.i,
                wait.eq(off - 1),
            ).Elif(wait != 0,
                wait.eq(wait - 1),
            ),
            self.o.eq(self.i & (wait == 0)),
        ]
