#
# flush.py: the IQ stream's flush, transmit stopped, emptied, started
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
# The IQ stream's flush: transmit stopped, its whole way emptied, and started
# again, as one sequence (REQ-IQ-003).
# Nothing is reset: every stage stops taking in and drops what it is still
# offered, in the order of the way, and the ring's pointers return to 0
# (RST-002: the AXI masters are never reset under a burst).
#
# `play` and `live` are a handshake with the player in the port's clock:
# `play` rises only while `live` is low, and `run` only once `live` is
# high, so that the sys half feeds crossing 29 only after the player has
# left Drain, however slow the port's clock. A stop with the port's clock
# gone does not wait for the player.

from math import ceil

from migen import If, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from migen.genlib.misc import WaitTimer
from litex.gen import LiteXModule

from bitqan.common.event_counter import EVENT_CROSSED_SOURCE_PERIODS, EVENT_CROSSED_SYS_PERIODS

# The step to which the settle time is rounded up.
FLUSH_SETTLE_STEP = 64


def flush_settle(slowest_clock_sys):
    """The clocks after the way is empty before the counts of the port's
    clock are final in sys, at the slowest port clock (ARCH-029): the last
    event is in its count through row 33 within EVENT_CROSSED_SOURCE_PERIODS
    of the port and EVENT_CROSSED_SYS_PERIODS of sys, a late first stage on
    either way of its crossing included, rounded up to a multiple of
    FLUSH_SETTLE_STEP.

    slowest_clock_sys: a clock of the slowest port in clocks of sys, the
    data port's figure. Returns an int."""
    clocks = EVENT_CROSSED_SOURCE_PERIODS * slowest_clock_sys + EVENT_CROSSED_SYS_PERIODS
    return ceil(clocks / FLUSH_SETTLE_STEP) * FLUSH_SETTLE_STEP


class Flush(LiteXModule):
    """Stops transmit, empties its whole way, and starts it again.

    Parameters:
      `slowest_clock_sys`: a clock of the slowest port in clocks of sys,
              the data port's figure, for the settle time.
    Signals, all in sys, each a register's output or a one-clock event:
      `enable` (in): iq_tx_enable.
      `tx_on`, `alive` (in): mode.tx is not 0; mode.alive.
      `ring_fault` (in): the ring's `fault`.
      `ring_empty`, `check_idle` (in): the ring's `empty`, the check's
              `idle`.
      `live` (in): the player's, through crossing 32.
      `run` (out): to the check and the ring; inverted, `clear` to the
              unpack.
      `play` (out): to the player, through crossing 31.
      `fault` (out): iq_tx_fault; set by `ring_fault`, cleared while
              `enable` is low.
      `latch` (out): one clock: the count of flushed packets is taken.
    Streams: none. Registers: none of software's.
    Clock domains: one, `sys`.
    """

    def __init__(self, slowest_clock_sys):
        """Builds the flush; the parameter is the class's."""
        self.enable = Signal()
        self.tx_on = Signal()
        self.alive = Signal()
        self.ring_fault = Signal()
        self.ring_empty = Signal()
        self.check_idle = Signal()
        self.live = Signal()
        self.run = Signal()
        self.play = Signal()
        self.fault = Signal()
        self.latch = Signal()

        # The fault holds until `enable` was low; any of four things stops
        # transmit.
        stop = Signal()
        self.sync += If(~self.enable, self.fault.eq(0)).Elif(self.ring_fault, self.fault.eq(1))
        self.comb += stop.eq(~self.enable | self.fault | ~self.tx_on | ~self.alive)

        # The sequence; `run` and `play` are registers that change with the
        # state.
        self.timer = timer = WaitTimer(flush_settle(slowest_clock_sys))
        self.fsm = fsm = FSM(reset_state="STOPPED")
        fsm.act("STOPPED",
            If(~stop & ~self.live & self.ring_empty & self.check_idle,
                NextValue(self.play, 1),
                NextState("START"),
            ),
        )
        fsm.act("START",
            If(stop,
                NextValue(self.play, 0),
                NextState("HALT"),
            ).Elif(self.live,
                NextValue(self.run, 1),
                NextState("RUN"),
            ),
        )
        fsm.act("RUN",
            If(stop,
                NextValue(self.run, 0),
                NextValue(self.play, 0),
                NextState("HALT"),
            ),
        )
        fsm.act("HALT",
            If(~self.live | ~self.alive, NextState("EMPTY")),
        )
        fsm.act("EMPTY",
            If(self.ring_empty & self.check_idle, NextState("SETTLE")),
        )
        fsm.act("SETTLE",
            timer.wait.eq(1),
            If(timer.done, NextState("STOPPED")),
        )
        self.sync += self.latch.eq(fsm.ongoing("SETTLE") & timer.done)
