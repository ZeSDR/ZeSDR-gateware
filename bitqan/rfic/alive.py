#
# alive.py: whether the port's clock runs and its domain is out of reset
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
# The data port's Alive: mode.alive, which tells the three users in sys whether
# the port's clock runs (ARCH-029). The domain's reset net and the front end's
# beat come in through rows 26 and 27; the clock counts as standing once the
# beat has not changed for RFIC_ALIVE_TIMEOUT clocks of sys, and as running
# from the first change seen after the reset's release. At the port's fastest
# clock, 122.88 MHz, a level of the beat still lasts longer than a
# clock of sys at 125 MHz (ARCH-004), so every level arrives; at the slowest
# a level lasts the data port's slowest_clock_sys, which the time-out must
# outlast at the rate the data port is given (ARCH-029).

from migen import If, Module, Signal
from migen.genlib.misc import WaitTimer

from bitqan.rfic.layouts import RFIC_ALIVE_TIMEOUT


class Alive(Module):
    """Say whether the port's clock runs and its domain is out of reset.

    Parameters:
        slowest_clock_sys: a clock of the slowest port in clocks of sys,
            the data port's figure at its rate.

    Signals, all in sys:
        in_reset (1, in): row 26, the domain's reset net.
        beat (1, in): row 27, the front end's beat.
        alive (1, out): a register, 0 after reset.

    No stream, no register of the bus. Clock domain: sys.
    """

    def __init__(self, slowest_clock_sys):
        """Builds the timer and the two registers; the parameter is the
        class's. A ValueError where a level of the beat that long, and a
        clock of its synchroniser's skew, would reach the time-out."""
        if slowest_clock_sys + 1 >= RFIC_ALIVE_TIMEOUT:
            raise ValueError(f"a beat of {slowest_clock_sys} clocks of sys reaches "
                             f"the time-out of {RFIC_ALIVE_TIMEOUT}")
        self.in_reset = Signal()
        self.beat = Signal()
        self.alive = Signal()

        # A change of the beat against the clock before.
        before = Signal()
        change = Signal()
        self.sync += before.eq(self.beat)
        self.comb += change.eq(self.beat != before)

        # The time-out: RFIC_ALIVE_TIMEOUT clocks without a change.
        self.submodules.timeout = timeout = WaitTimer(RFIC_ALIVE_TIMEOUT)
        self.comb += timeout.wait.eq(~change)

        # Standing to alive with a change out of reset; alive to standing
        # with the reset or the time-out.
        self.sync += If(self.alive,
            self.alive.eq(~self.in_reset & ~timeout.done),
        ).Else(
            self.alive.eq(change & ~self.in_reset),
        )
