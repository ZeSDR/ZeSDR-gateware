#
# testcontrol.py: a test started and stopped so that its parts belong together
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
# The data port's TestControl: the test of the chip's sequence started and
# stopped in sys, so that its length, its start and its counts belong together.
# The length is taken with the start and crosses with `go` as one value in row
# 19, which makes the pair consistent without a commit register (REG-003); the
# counts are cleared in sys, where they are read, in the clock the test starts.
# A test starts only the settle time, rfic_settle() clocks of sys, after the
# last stop with the port's clock alive, so that the port has stopped
# comparing and its last counts and `done` have come back: a test never
# counts the words of the one before. A test never spans a reset of the chip
# or a standing clock: it ends when `alive` falls, and starts anew when the
# clock is back, with its counts cleared.

from migen import If, Module, Signal
from migen.genlib.fsm import FSM, NextState
from migen.genlib.misc import WaitTimer

from bitqan.rfic.layouts import RFIC_TEST_LENGTH_BITS


class TestControl(Module):
    """Start and stop a test so that its length, its start and its counts
    belong together.

    Parameters:
        settle: the settle time in clocks of sys, rfic_settle() at the
            data port's slowest clock.

    Signals, all in sys:
        run (1, in), length (32, in): from Registers.
        alive (1, in): from Alive.
        done_in (1, in): row 24, the checker's `done`.
        go (1, out), length_out (32, out): for row 19's settings;
            registers.
        clear (1, out): clears the test's three counts of row 23, high in
            the clock the test starts; a register.
        done (1, out): for rfic_done; a register.

    No stream, no register of the bus. Clock domain: sys.
    """

    def __init__(self, settle):
        """Builds the state machine and its registers; the parameter is
        the class's."""
        self.run = Signal()
        self.length = Signal(RFIC_TEST_LENGTH_BITS)
        self.alive = Signal()
        self.done_in = Signal()
        self.go = Signal()
        self.length_out = Signal(RFIC_TEST_LENGTH_BITS)
        self.clear = Signal()
        self.done = Signal()

        # The settle timer counts while stopped with the clock alive.
        self.submodules.settle = settle = WaitTimer(settle)
        self.submodules.fsm = fsm = FSM(reset_state="STOPPED")
        self.comb += settle.wait.eq(fsm.ongoing("STOPPED") & self.alive)

        # Stopped to running when asked and settled; running to stopped
        # when no longer asked or the clock is gone.
        starts = Signal()
        stays = Signal()
        self.comb += [
            starts.eq(fsm.ongoing("STOPPED") & self.run & settle.done),
            stays.eq(fsm.ongoing("RUNNING") & self.run & self.alive),
        ]
        fsm.act("STOPPED",
            If(starts, NextState("RUNNING")),
        )
        fsm.act("RUNNING",
            If(~stays, NextState("STOPPED")),
        )

        # On the way into running, in one clock: `go` rises, the length is
        # taken and the counts are cleared. `done` is this test's alone.
        self.sync += [
            self.go.eq(starts | stays),
            self.clear.eq(starts),
            If(starts, self.length_out.eq(self.length)),
            self.done.eq(self.done_in & fsm.ongoing("RUNNING")),
        ]
