#
# fbclock.py: the transmit clock gated: on with a direction, and 255 more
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
# The data port's FbClock: FB_CLK runs while a direction is on and
# RFIC_FB_CLK_LINGER clocks after the last went off, so that the chip samples
# ENABLE and TXNRX low on it. With both directions off the clock stops, what a
# direction does not use is off (REQ-BRD-008). After a reset FB_CLK stays
# off.
#
# Written for sys and renamed into rfic by DataPort.

from migen import If, Module, Signal

from bitqan.rfic.layouts import RFIC_CHANNELS, RFIC_FB_CLK_LINGER, direction_on


class FbClock(Module):
    """Gate the transmit clock: on with a direction, and
    RFIC_FB_CLK_LINGER clocks more.

    Signals:
        rx, tx (2 each, in, rfic): the mode's masks in force, the latch's
            registers.
        run (1, out, rfic): FB_CLK runs; a register, 0 after reset.

    No stream, no register of the bus. Clock domain: rfic (written as
    sys).
    """

    def __init__(self):
        """Builds the counter."""
        self.rx = Signal(RFIC_CHANNELS)
        self.tx = Signal(RFIC_CHANNELS)
        self.run = Signal()

        # The clocks left after the last direction went off: loaded while
        # one is on, counted down after.
        left = Signal(max=RFIC_FB_CLK_LINGER + 1)
        on = Signal()
        self.comb += on.eq(direction_on(self.rx, self.tx))
        self.sync += [
            If(on, left.eq(RFIC_FB_CLK_LINGER)).Elif(left != 0, left.eq(left - 1)),
            self.run.eq(on | (left != 0)),
        ]
