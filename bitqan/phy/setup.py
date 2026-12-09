#
# setup.py: the PHY advertises Energy-Efficient Ethernet, once after reset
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
# PHYSetup: once after reset, without software, the PHY is made to advertise
# Energy-Efficient Ethernet for 100BASE-TX and 1000BASE-T, and auto-negotiation
# is restarted only if a bit was missing (REQ-BRD-008). All frames are clause
# 22, to the PHY at its address. The EEE advertisement is register 60 of MMD 7,
# reached through registers 13 and 14 (IEEE 802.3 annex 22D):
#
#   0  wait setup_delay
#   1  write 13 = 0x0007        MMD 7, an address follows
#   2  write 14 = 0x003c        register 60
#   3  write 13 = 0x4007        MMD 7, data, no step
#   4  read 14                  all ones: no PHY, done; both bits: done
#   5  write 14 = what was read, with bits 1 and 2 set
#   6  read 0                   all ones: no PHY, done
#   7  write 0 = what was read, with bit 9 set: restarted, done
#
# The PHY keeps its registers across a reset of the board, so the set-up
# runs after every reset and finds what an earlier load or a tool left. An
# advertisement that is whole is left alone, and the link with it. The
# master is the set-up's until `done`: MDIOMaster holds the registers'
# frames back meanwhile.

from migen import If, NextState, NextValue, Record, Signal
from migen.genlib.fsm import FSM
from migen.genlib.misc import WaitTimer
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.phy.layouts import mdio_op_word, mdio_reply, mdio_request, setup

# Clause 22's opcodes; the registers: MMD access control and data, basic
# control.
SETUP_C22_READ, SETUP_C22_WRITE = 0b10, 0b01
SETUP_MACR, SETUP_MAADR, SETUP_BMCR = 13, 14, 0

# MMD 7 and its EEE advertisement; MACR's function "data, no step"; the
# advertisement's bits for 100BASE-TX and 1000BASE-T; BMCR's restart of
# auto-negotiation; what a read gives without a PHY.
SETUP_MMD_AN = 0x0007
SETUP_EEE_ADV = 0x003c
SETUP_MACR_DATA = 0x4000
SETUP_EEE_BITS = 0b110
SETUP_RESTART_AN = 1 << 9
SETUP_NO_PHY = 0xffff


class PHYSetup(LiteXModule):
    """The PHY's EEE advertisement, set once after reset, in sys.

    Parameters:
        sys_clk_freq: the frequency of sys.
        phy_address:  the PHY's MDIO address, the board's.
        setup_delay:  seconds after reset before the PHY answers MDIO, the
                      board's (100 ms).

    Streams:
        request (mdio_request, out, sys): the frame it asks for; `valid`,
                      `op` and `data` are registers, loaded when a state is
                      entered; `valid` falls in the clock after the word
                      was taken.
        reply (mdio_reply, in, sys): the frame has ended, a read's value;
                      `ready` is the constant 1.

    Signals:
        setup (record setup, out, sys): `done`, `restarted`, `no_phy`,
                      `eee_adv`, registers; all 0 after reset, unchanged
                      after `done`.

    No register block. Clock domain: sys.
    """

    def __init__(self, sys_clk_freq, phy_address, setup_delay):
        """Builds the set-up; the parameters are the class's."""
        self.request = request = stream.Endpoint(mdio_request)
        self.reply = reply = stream.Endpoint(mdio_reply)
        self.setup = Record(setup)
        self.comb += reply.ready.eq(1)

        # The advertisement, as it was read.
        found = self.setup.eee_adv

        # A request's `valid` falls in the clock after it was taken.
        self.sync += If(request.valid & request.ready, request.valid.eq(0))

        def ask(state, opcode, reg, data=0):
            """The actions that enter `state` with its request offered."""
            return [
                NextState(state),
                NextValue(request.valid, 1),
                NextValue(request.op, mdio_op_word(reg, phy_address, opcode)),
                NextValue(request.data, data),
            ]

        # Step 0: the wait from the end of the reset; it stands in DONE.
        # Its end is taken from a register, `waited`, a clock behind the
        # timer's, so that the timer's compare of its count with 0 and the
        # loading of the first request are not one path (ARCH-062).
        self.wait = WaitTimer(int(setup_delay * sys_clk_freq))
        self.fsm = fsm = FSM(reset_state="WAIT")
        waited = Signal()
        self.comb += self.wait.wait.eq(fsm.ongoing("WAIT"))
        self.sync += waited.eq(self.wait.done)
        fsm.act("WAIT",
            If(waited, *ask("SELECT_DEVICE", SETUP_C22_WRITE, SETUP_MACR, SETUP_MMD_AN)),
        )

        # Steps 1 to 3: MMD 7's register 60, selected for data.
        fsm.act("SELECT_DEVICE",
            If(reply.valid, *ask("SELECT_REGISTER", SETUP_C22_WRITE, SETUP_MAADR,
                                 SETUP_EEE_ADV)),
        )
        fsm.act("SELECT_REGISTER",
            If(reply.valid, *ask("SELECT_DATA", SETUP_C22_WRITE, SETUP_MACR,
                                 SETUP_MACR_DATA | SETUP_MMD_AN)),
        )
        fsm.act("SELECT_DATA",
            If(reply.valid, *ask("READ_ADV", SETUP_C22_READ, SETUP_MAADR)),
        )

        # Step 4: the advertisement, kept; no PHY, or both bits set: done.
        fsm.act("READ_ADV",
            If(reply.valid,
                NextValue(found, reply.data),
                If(reply.data == SETUP_NO_PHY,
                    NextValue(self.setup.no_phy, 1),
                    NextState("DONE"),
                ).Elif((reply.data & SETUP_EEE_BITS) == SETUP_EEE_BITS,
                    NextState("DONE"),
                ).Else(
                    *ask("SET_ADV", SETUP_C22_WRITE, SETUP_MAADR, reply.data | SETUP_EEE_BITS),
                ),
            ),
        )

        # Steps 5 to 7: both bits written, auto-negotiation restarted with
        # the control register's other bits kept.
        fsm.act("SET_ADV",
            If(reply.valid, *ask("READ_CONTROL", SETUP_C22_READ, SETUP_BMCR)),
        )
        fsm.act("READ_CONTROL",
            If(reply.valid,
                If(reply.data == SETUP_NO_PHY,
                    NextValue(self.setup.no_phy, 1),
                    NextState("DONE"),
                ).Else(
                    *ask("RESTART", SETUP_C22_WRITE, SETUP_BMCR, reply.data | SETUP_RESTART_AN),
                ),
            ),
        )
        fsm.act("RESTART",
            If(reply.valid,
                NextValue(self.setup.restarted, 1),
                NextState("DONE"),
            ),
        )

        # Done: nothing changes any more. A state without actions would
        # take the reset state's in Migen's FSM, so DONE has one.
        fsm.act("DONE",
            NextValue(self.setup.done, 1),
        )
