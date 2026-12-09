#
# beat.py: the IQ stream's beat, the header-only packet due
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
# The IQ stream's beat: the header-only packet is due `iq_idle_ms` after a
# payload last began (REQ-IQ-006); a module of the sender (MOD-001). The
# millisecond is Migen's WaitTimer; `elapsed` counts milliseconds and returns
# to 0 in the clock after `begun`. While the slot is not set or `iq_idle_ms` is
# 0 the timer stands and `elapsed` is 0, so the first header-only packet leaves
# `iq_idle_ms` after the slot is set.

from migen import If, Signal
from migen.genlib.misc import WaitTimer
from litex.gen import LiteXModule

# `iq_idle_ms`, the milliseconds without a payload before a header-only
# packet; the milliseconds of a second.
BEAT_IDLE_BITS = 11
BEAT_MS_PER_S = 1000


class Beat(LiteXModule):
    """Finds the header-only packet due.

    Signals:  `set` (in): status.set of slot 1.
              `idle_ms` (in, BEAT_IDLE_BITS): `iq_idle_ms`, a register's
              output.
              `begun` (in): the sender's register: a payload began.
              `due` (out): a register: `set` is high, `idle_ms` is not 0
              and `elapsed` has reached `idle_ms`.
    Streams:  none.
    Registers: none of software's.
    Clock domains: one, `sys`.

    sys_clk_freq: sys's frequency in Hz, for the millisecond.
    """

    def __init__(self, sys_clk_freq):
        """Builds the timer and the count; the parameter is the class's."""
        self.set = Signal()
        self.idle_ms = Signal(BEAT_IDLE_BITS)
        self.begun = Signal()
        self.due = Signal()

        # The millisecond, and the milliseconds since a payload last began;
        # both stand while the slot is not set or `iq_idle_ms` is 0.
        running = Signal()
        elapsed = Signal(BEAT_IDLE_BITS)
        self.timer = timer = WaitTimer(sys_clk_freq // BEAT_MS_PER_S - 1)
        self.comb += [
            running.eq(self.set & (self.idle_ms != 0)),
            timer.wait.eq(running & ~self.begun & ~timer.done),
        ]
        self.sync += [
            If(~running | self.begun,
                elapsed.eq(0),
            ).Elif(timer.done & (elapsed < self.idle_ms),
                elapsed.eq(elapsed + 1),
            ),
            self.due.eq(running & (elapsed >= self.idle_ms)),
        ]
