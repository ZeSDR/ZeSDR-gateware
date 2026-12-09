#
# event_counter.py: EventCounter, an event counted in whatever domain it
#   happens, for software to read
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
# The library's EventCounter: every way a frame or a sample can be dropped
# has one (LOSS-001). The event is registered before it counts, so no path of a
# datapath ends in the 32-bit adder. From another domain an 8-bit running count
# crosses on one ValueCrossing for all of the counter's events, and sys adds
# what it moved by; no Gray counter is written (CDC-001).
#
# A count may be fed by several pulses, in sys: it adds the number of them
# high in a clock, so that two losses in one clock count two and no block
# sums its pulses by hand (COMP-001, LOSS-001).
#
# `clear` and an addition in the same clock: the count before is dropped,
# and the event that was on its way (in the event's register) is counted
# after it. That is how "clear wins over an addition" and "clear loses no
# event" hold together.

from functools import reduce
from operator import add

from migen import Cat, Module, Mux, Signal

from bitqan.common.value_crossing import (VALUE_CROSSING_LATE_PERIODS,
                                          VALUE_CROSSING_RECEIVER_PERIODS,
                                          VALUE_CROSSING_SENDER_PERIODS, ValueCrossing)

# A count's width: it wraps at 2^32.
EVENT_COUNT_BITS = 32

# The running count of an event in another domain, which wraps; sys takes
# its steps modulo 2^8.
EVENT_RUNNING_BITS = 8

# An event is in its count, in sys, or in its running count, from another
# domain, EVENT_SOURCE_CLOCKS clocks of its domain after the clock it came
# in (its register, the count). From another domain a word at the
# crossing's `o` is in `count` EVENT_SYS_CLOCKS clocks of sys later (the
# step, the count).
EVENT_SOURCE_CLOCKS = 2
EVENT_SYS_CLOCKS = 2

# From another domain an event is in its count within
# EVENT_CROSSED_SOURCE_PERIODS periods of its domain and
# EVENT_CROSSED_SYS_PERIODS of sys: its running count, the crossing's round and
# latency with a late first stage on either way, and the step.
EVENT_CROSSED_SOURCE_PERIODS = (EVENT_SOURCE_CLOCKS + VALUE_CROSSING_SENDER_PERIODS
                                + VALUE_CROSSING_LATE_PERIODS)
EVENT_CROSSED_SYS_PERIODS = (VALUE_CROSSING_RECEIVER_PERIODS + VALUE_CROSSING_LATE_PERIODS
                             + EVENT_SYS_CLOCKS)


class EventCounter(Module):
    """Counts of events, for registers that software reads.

    Parameters:
        cd:          the domain of `event`.
        amount_bits: the width of `amount`; 0 counts 1 per event. sys only.
        events:      the counts: a number, each count fed by one pulse; or
                     a tuple of each count's pulses, (1, 2) for two counts
                     of which the second is fed by two. A count of several
                     pulses in sys only, and without an amount.

    Signals:
        event (a bit a pulse, in, cd): the counts' pulses side by side, a
                                count's next to each other, the counts in
                                their order; counted in every clock a
                                pulse is high.
        amount (list of amount_bits, in, cd): what each event adds.
        clear (a bit a count, in, sys): sets that count to 0.
        count (list of 32, out, sys): the counts, for the block's
                                CSRStatus; they wrap at 2^32.

    No stream, no register of its own. Clock domains: cd and sys.
    """

    def __init__(self, cd="sys", amount_bits=0, events=1):
        """Builds the counter; the parameters are the class's."""
        pulses = (1,) * events if isinstance(events, int) else tuple(events)
        crossing = cd != "sys"
        if crossing and amount_bits:
            raise ValueError("an amount is counted in sys only")
        if max(pulses) > 1 and (crossing or amount_bits):
            raise ValueError("a count of several pulses in sys only, without an amount")
        self.event = Signal(sum(pulses))
        self.amount = [Signal(amount_bits) for _ in pulses] if amount_bits else []
        self.clear = Signal(len(pulses))
        self.count = [Signal(EVENT_COUNT_BITS) for _ in pulses]

        # What each count adds in sys, from registers: its pulses, its
        # amount, or its step of the running count.
        if crossing:
            additions = self._crossed(cd, len(pulses))
        else:
            additions = self._registered(pulses)

        # The counts: a clear drops the count before, not the addition on
        # its way.
        for k, count in enumerate(self.count):
            self.sync += count.eq(Mux(self.clear[k], 0, count) + additions[k])

    def _registered(self, pulses):
        """The pulses of sys and the amounts, registered (clock n);
        returns what each count adds (clock n + 1): its amount where its
        one pulse is high, else the number of its pulses high.

        pulses: the tuple of each count's pulses."""
        taken = Signal(sum(pulses))
        self.sync += taken.eq(self.event)
        additions = []
        first = 0
        for k, n in enumerate(pulses):
            mine = [taken[first + j] for j in range(n)]
            first += n
            if self.amount:
                amount = Signal(len(self.amount[k]), reset_less=True)
                self.sync += amount.eq(self.amount[k])
                additions.append(Mux(mine[0], amount, 0))
            else:
                additions.append(reduce(add, mine))
        return additions

    def _crossed(self, cd, events):
        """The events of another domain: registered, counted in 8-bit
        running counts that wrap, crossed together on one ValueCrossing;
        returns what each adds in sys, registered: the step of its running
        count since the clock before."""
        # In cd: the event's register, which its domain's reset clears, and
        # the running counts, which have no reset, so that a reset of one
        # domain alone adds nothing.
        taken = Signal(events)
        running = [Signal(EVENT_RUNNING_BITS, reset_less=True) for _ in range(events)]
        sync_cd = getattr(self.sync, cd)
        sync_cd += taken.eq(self.event)
        sync_cd += [run.eq(run + taken[k]) for k, run in enumerate(running)]

        # The running counts into sys, as one word.
        width = EVENT_RUNNING_BITS * events
        self.submodules.crossing = ValueCrossing(width, cd, "sys")
        self.comb += self.crossing.i.eq(Cat(*running))

        # In sys: the first valid word after sys's reset is the start; from
        # then on each step, modulo 2^8, into a register.
        started = Signal()
        before = Signal(width, reset_less=True)
        self.sync += [
            started.eq(self.crossing.valid),
            before.eq(self.crossing.o),
        ]
        additions = []
        for k in range(events):
            bits = slice(k * EVENT_RUNNING_BITS, (k + 1) * EVENT_RUNNING_BITS)
            step = Signal(EVENT_RUNNING_BITS)
            self.sync += step.eq(Mux(started, self.crossing.o[bits] - before[bits], 0))
            additions.append(step)
        return additions

