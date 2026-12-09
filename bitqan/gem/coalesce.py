#
# coalesce.py: Coalesce, when transmit's interrupt events are due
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
# Linux's MAC's Coalesce (REQ-NET-007): a run of sent frames costs one
# interrupt, and a single frame still gets its own soon. Two times in
# microseconds: `short` without a further event, `long` after the first event
# at most. Migen's WaitTimer does not fit: `quiet` starts again with every
# event while `age` runs on. While nothing is pending its counters stand, the
# divider too (RES-002).

from migen import If, Signal
from litex.gen import LiteXModule

# The bits of a time, in microseconds; both counters stop at its top.
COALESCE_TIME_BITS = 16
COALESCE_TIME_MAX = 2**COALESCE_TIME_BITS - 1


class Coalesce(LiteXModule):
    """Says when transmit's interrupt events are due.

    clocks: the clocks of sys in a microsecond, at least 1 (125 at
            125 MHz); LinuxMac makes it from sys's frequency.

    Signals, all in sys:
      pending  in: transmit's events wait to be handled, a level made of
               registers (GemRegisters' equation).
      event    in: another one of them happens, a pulse.
      short    in, 16 bits: microseconds without a further event after
               which they are due; 0: at once. Read in every clock.
      long     in, 16 bits: microseconds after the first event after
               which they are due anyway; 0: at once. Read in every clock.
      due      out, a register: report them; high until `pending` falls.
    Registers: none of the bus. Clock domain: sys.
    """

    def __init__(self, clocks):
        """Builds the timer; the parameter is the class's. Raises
        ValueError for fewer than one clock a microsecond."""
        if clocks < 1:
            raise ValueError("a microsecond has at least one clock")
        self.pending = Signal()
        self.event = Signal()
        self.short = Signal(COALESCE_TIME_BITS)
        self.long = Signal(COALESCE_TIME_BITS)
        self.due = Signal()

        # The divider gives a tick every microsecond; the two times count
        # the ticks since the last event and since the first.
        divider = Signal(max=max(clocks, 2))
        tick = Signal()
        quiet = Signal(COALESCE_TIME_BITS)
        age = Signal(COALESCE_TIME_BITS)
        self.comb += tick.eq(divider == clocks - 1)

        # Nothing pending: everything at 0 and standing.
        self.sync += If(~self.pending,
            divider.eq(0),
            quiet.eq(0),
            age.eq(0),
            self.due.eq(0),
        ).Else(
            # Pending: the divider counts; a tick moves both times, an
            # event starts `quiet` again; both stop at their top.
            If(tick, divider.eq(0)).Else(divider.eq(divider + 1)),
            If(tick & (age != COALESCE_TIME_MAX), age.eq(age + 1)),
            If(self.event,
                quiet.eq(0),
            ).Elif(tick & (quiet != COALESCE_TIME_MAX),
                quiet.eq(quiet + 1),
            ),
            # Due in the clock after a time is reached, and staying.
            If((quiet >= self.short) | (age >= self.long), self.due.eq(1)),
        )
