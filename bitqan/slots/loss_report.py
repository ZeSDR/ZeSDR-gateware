#
# loss_report.py: LossReport, a user's losses given to the bank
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
# LossReport: what a user inside the block counts into one of its slot's
# counts, added up and given to one input of the block's CounterBank
# (ARCH-074), at most one event every LOSS_REPORT_SPACING clocks, so that the
# input never sees two events closer than the bank's spacing (LOSS-001: every
# loss counts, and counts once). The Test Stream's source has one, for the
# payloads it had no room for (ARCH-018).

from migen import C, If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net.frame import NET_SLOT_BITS
from bitqan.slots.layouts import SLOT_AMOUNT_BITS, SLOT_EVENT_SPACING, event_index, slots_event_sum

# The fewest clocks between two events: one more than the bank's spacing.
LOSS_REPORT_SPACING = SLOT_EVENT_SPACING + 1


class LossReport(LiteXModule):
    """A user's count, added up and given to the bank.

    Signals:
      add    in, SLOT_AMOUNT_BITS: what the user adds to the count in this
             clock (1 for a payload lost). What it gathers between two
             events must fit 16 bits.
    Streams:
      event  source, slots_event_sum: what the count gathered since its
             last event, `amount` the sum; one event every
             LOSS_REPORT_SPACING clocks at most. Registers; never waits.
    Registers: none. Clock domain: sys.

    slot:  the slot whose count it moves, an int.
    count: the count's number in the slot (SLOT_TX_DROPPED, ...).
    """

    def __init__(self, slot, count):
        """Builds the report; the arguments are the class's."""
        self.add = Signal(SLOT_AMOUNT_BITS)
        self.event = stream.Endpoint(slots_event_sum)

        # What is not yet given.
        total = Signal(SLOT_AMOUNT_BITS)

        # Due: the spacing has passed and the count has some.
        since = Signal(max=LOSS_REPORT_SPACING + 1)
        due = Signal()
        self.comb += due.eq((since == LOSS_REPORT_SPACING) & (total != 0))

        # The count adds what it is given; given to the bank, it starts
        # again from what it is given in that clock.
        self.sync += If(due,
            total.eq(self.add),
        ).Else(
            total.eq(total + self.add),
        )

        # The spacing.
        self.sync += If(due,
            since.eq(1),
        ).Elif(since != LOSS_REPORT_SPACING,
            since.eq(since + 1),
        )

        # The event, from registers.
        self.sync += [
            self.event.valid.eq(due),
            self.event.index.eq(event_index(C(slot, NET_SLOT_BITS), count)),
            self.event.amount.eq(total),
        ]
