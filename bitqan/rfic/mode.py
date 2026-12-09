#
# mode.py: the mode from the registers, in an order the port can follow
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
# The data port's Mode: the two channel masks and the port's kind from
# rfic_enable and rfic_one_channel (ARCH-023, ARCH-079), and with them the
# domain's reset and the amplifier's gate, which follow from the same bits. The
# domain is held while the chip is, by rfic_enable, by the PS's line 0 or by
# the power-on hold, and while rfic_enable's port bit holds it alone
# (ARCH-024, ARCH-095): its masks are 0 then, and its reset is set.
#
# The port's clock sees a setting up to a round and the latency of row 19's
# crossing late, and a value that comes and goes within a round does not cross
# at all. So a run starts only after "both off" has lasted the settle time,
# rfic_settle() clocks of sys, with the port's clock alive: long enough, at the
# slowest clock, for the port to take it, send its closing word, return its
# time to 0 and bring that 0 back (REQ-IQ-002). And the kind and the channels
# change only while both directions are off: a commit (rfic_apply) of another
# rfic_one_channel while a direction is on ends the run, and the new
# configuration is taken a settle time later, so the port never sees them
# change in a run. A direction that joins or leaves a running one is in the
# masks at once.

from migen import If, Module, Mux, Record, Signal
from migen.genlib.fsm import FSM, NextState
from migen.genlib.misc import WaitTimer

from bitqan.common.time_base import TIME_BITS
from bitqan.rfic.layouts import RFIC_BOTH_CHANNELS, RFIC_CHANNEL_1, RFIC_CHANNEL_2, mode

# rfic_one_channel's bits: one channel, receive on RX2, transmit on TX2.
RFIC_CONFIG_BITS = 3
RFIC_CONFIG_SINGLE, RFIC_CONFIG_RX2, RFIC_CONFIG_TX2 = 0, 1, 2


def channel_mask(config, second):
    """A direction's mask while it is on, as gateware: both channels with
    two, with one the channel its bit of the configuration names.

    config: the configuration (3 bits). second: the index of the
    direction's bit, RFIC_CONFIG_RX2 or RFIC_CONFIG_TX2.
    Returns a Migen value of 2 bits."""
    one = Mux(config[second], RFIC_CHANNEL_2, RFIC_CHANNEL_1)
    return Mux(config[RFIC_CONFIG_SINGLE], one, RFIC_BOTH_CHANNELS)


class Mode(Module):
    """The mode from the registers, in an order the port's clock is
    certain to follow.

    Parameters:
        settle: the settle time in clocks of sys, rfic_settle() at the
            data port's slowest clock.

    Signals, all in sys:
        enable_rx, enable_tx (1 each, in): rfic_enable's directions, as
            rfic_apply committed them.
        enable_reset (1, in): rfic_enable's reset bit, as written.
        enable_port (1, in): rfic_enable's port bit, as written: row 17's
            reset without the chip's.
        one_channel (3, in): rfic_one_channel as rfic_apply committed it:
            one channel, receive on RX2, transmit on TX2.
        tx_amp (1, in): rfic_tx_amp.
        rst_n (1, in): row 18, RESETB as the PS's line 0 drives it.
        hold (1, in): PowerOnHold's register.
        alive (1, in): Alive's register.
        time_in (64, in): row 22, the time base's count.
        mode (layouts.mode, out): rx, tx, time, alive; registers.
        settings_rx, settings_tx (2 each, out): the masks, for row 19.
        settings_single, settings_rx2 (1 each, out): the configuration's
            kind and receive channel, for row 19.
        domain_reset (1, out): row 17's reset; a register, 1 after reset.
        amp (1, out): the amplifier's pad; a register.

    No stream, no register of the bus. Clock domain: sys.
    """

    def __init__(self, settle):
        """Builds the state machine and its registers; the parameter is
        the class's."""
        self.enable_rx = Signal()
        self.enable_tx = Signal()
        self.enable_reset = Signal()
        self.enable_port = Signal()
        self.one_channel = Signal(RFIC_CONFIG_BITS)
        self.tx_amp = Signal()
        self.rst_n = Signal()
        self.hold = Signal()
        self.alive = Signal()
        self.time_in = Signal(TIME_BITS)
        self.mode = Record(mode)
        self.settings_rx = self.mode.rx
        self.settings_tx = self.mode.tx
        self.domain_reset = Signal(reset=1)
        self.amp = Signal()

        # The configuration in use, and its two bits for row 19.
        config = Signal(RFIC_CONFIG_BITS)
        self.settings_single = config[RFIC_CONFIG_SINGLE]
        self.settings_rx2 = config[RFIC_CONFIG_RX2]

        # The domain is held: the chip in reset, whoever holds it
        # (ARCH-095's hold too), or the port alone (ARCH-024);
        # a direction is asked for;
        # the configuration written is the one in use.
        held = Signal()
        asked = Signal()
        same = Signal()
        self.comb += [
            held.eq(self.enable_reset | self.enable_port | ~self.rst_n | self.hold),
            asked.eq(self.enable_rx | self.enable_tx),
            same.eq(self.one_channel == config),
        ]

        # The settle timer counts while both directions are off and the
        # port's clock is alive; the clock in which Off takes a new
        # configuration clears it.
        self.submodules.settle = settle = WaitTimer(settle)
        self.submodules.fsm = fsm = FSM(reset_state="HELD")
        take = Signal()
        self.comb += [
            take.eq(fsm.ongoing("OFF") & settle.done & ~same),
            settle.wait.eq(fsm.ongoing("OFF") & self.alive & ~take),
        ]

        # The states: Held while the chip is in reset, the configuration
        # following the register; Off, where it is taken a settle time
        # after the last change; On, where it is kept.
        starts = Signal()
        stays = Signal()
        self.comb += [
            starts.eq(fsm.ongoing("OFF") & ~held & settle.done & same & asked),
            stays.eq(fsm.ongoing("ON") & ~held & same & asked),
        ]
        fsm.act("HELD",
            If(~held, NextState("OFF")),
        )
        fsm.act("OFF",
            If(held, NextState("HELD")).Elif(starts, NextState("ON")),
        )
        fsm.act("ON",
            If(held, NextState("HELD")).Elif(~stays, NextState("OFF")),
        )
        self.sync += [
            If(fsm.ongoing("HELD") | take, config.eq(self.one_channel)),
        ]

        # The masks take, in every clock, those of the state the machine
        # goes to: the enable bits with the configuration for On, 0 else.
        going_on = Signal()
        self.comb += going_on.eq(starts | stays)
        self.sync += [
            self.mode.rx.eq(Mux(going_on & self.enable_rx, channel_mask(config, RFIC_CONFIG_RX2), 0)),
            self.mode.tx.eq(Mux(going_on & self.enable_tx, channel_mask(config, RFIC_CONFIG_TX2), 0)),
        ]

        # The domain's reset; the time as sys sees it, while the machine goes
        # to On with the clock alive, so that it is 0 with the masks; the
        # amplifier's gate; `alive` is Alive's register.
        self.sync += [
            self.domain_reset.eq(held),
            self.mode.time.eq(Mux(going_on & self.alive, self.time_in, 0)),
            self.amp.eq(self.tx_amp & (self.mode.tx != 0)),
        ]
        self.comb += self.mode.alive.eq(self.alive)
