#
# eye.py: the receive delay and pairing, set by registers; rgmii_rx_eye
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
# EyeScan (its registers, "rgmii_rx_eye"): the receive delay and the sample
# pairing, settable at run time, and what tells a good setting from a bad one.
# All five receive lines pass the library's InputDelay, in their bank's delay
# group (ARCH-032), at one tap; the delay's control is in sys and holds no
# crossing, so it is this module's. The pairing is the register `align`, which
# row 6's crossing takes into eth_rx for RGMIIReceive.
#
# The JTAG tool (ARCH-053) finds an eye by the registers delay, taps,
# tap_fs, ui_fs, good and bad under one prefix and reads every other
# register of the block as a counter. It steps
# `delay` through its 32 taps, once with `align` 0 and once with 1, and at
# each point reads the counts before and after some traffic. On one time
# axis pairing 0's tap t is at t taps and pairing 1's half a period more
# (ui_fs plus t taps). The module computes nothing of this: it sets, and
# shows the counts.
#
# A delay cell starts at tap 0, not at the built tap, and can lose its tap:
# InputDelay loads `delay` in the clock after a write, and again whenever a
# line has not held it for 2^16 clocks while the reference is ready; `loads`
# counts the second kind. The cells have no reset: after a reset of the PS
# alone they keep their tap.

from migen import Cat, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRStatus, CSRStorage

from bitqan.common.event_counter import EVENT_COUNT_BITS, EventCounter
from bitqan.common.input_delay import (FS_PER_S, INPUT_DELAY_TAP_BITS, INPUT_DELAY_TAPS, InputDelay,
                                       input_delay_tap_fs)
from bitqan.phy.layouts import RGMII_CLK_FREQ, counts

# The width of the register of the taps (the JTAG tool's, kept); the two
# samples of a clock are half a period of RGMII's clock apart. The taps and
# a tap's size are the library's InputDelay's.
EYE_TAPS_BITS = 8
EYE_SAMPLES_PER_CLOCK = 2

# The registers' places in the block rgmii_rx_eye.
(EYE_N_DELAY, EYE_N_TAPS, EYE_N_TAP_FS, EYE_N_UI_FS, EYE_N_TAP, EYE_N_LOADS, EYE_N_ALIGN,
 EYE_N_FRAMES, EYE_N_GOOD, EYE_N_BAD) = range(10)


class EyeScan(LiteXModule):
    """The receive delay and the pairing, set by registers, in sys.

    Parameters:
        pads:        the board's `eth` pads: `rx_ctl`, `rx_data` (4).
        rx_tap:      the board's built tap, `delay` after reset.
        delay_clk_freq: the board's delay reference's frequency.
        delay_group: the delay group of the RGMII pins' I/O bank, as its
                     reference's.

    Signals:
        ready (1, in, sys): the board's delay_ready, the bank's reference
                     ready (row 16).
        counts (record counts, in, sys): frames from the PHY, good, bad.
        delayed (5, out, no clock): the delayed lines, bit 0 RX_CTL, bits 1
                     to 4 RXD0 to RXD3; the pins' own path through the
                     primitives, with no register (IF-002 is not meant
                     for it).
        align.storage (1, out, sys): the register align, the source of row
                     6's crossing, with nothing between (REG-001).

    Registers (the block rgmii_rx_eye): delay (0), taps (1), tap_fs (2),
    ui_fs (3), tap (4), loads (5), align (6), frames (7), good (8), bad
    (9). Clock domain: sys. A written delay is in the cells two clocks
    after the write's strobe; a written align in eth_rx a clock of sys
    and two of eth_rx later, behind row 6.
    """

    def __init__(self, pads, rx_tap, delay_clk_freq, delay_group):
        """Builds the eye scan; the parameters are the class's."""
        self.ready = Signal()
        self.counts = Record(counts)
        lines = [pads.rx_ctl] + [pads.rx_data[k] for k in range(len(pads.rx_data))]
        self._registers(rx_tap, delay_clk_freq)

        # The five delays at one tap, in the bank's group; `delay` is their
        # value and its write their load; line 0's tap is shown.
        self.delays = InputDelay(lines, rx_tap, delay_clk_freq, delay_group)
        self.delayed = Cat(*self.delays.delayed)
        self.comb += [
            self.delays.value.eq(self.delay.storage),
            self.delays.load.eq(self.delay.re),
            self.delays.ready.eq(self.ready),
            self.tap.status.eq(self.delays.held[0]),
        ]

        # The loads because a line did not hold its tap, counted.
        self.reloads = EventCounter()
        self.comb += [
            self.reloads.event.eq(self.delays.reloaded),
            self.loads.status.eq(self.reloads.count[0]),
        ]

        # The three views of the counts.
        self.comb += [
            self.frames.status.eq(self.counts.frames),
            self.good.status.eq(self.counts.good),
            self.bad.status.eq(self.counts.bad),
        ]

    def _registers(self, rx_tap, delay_clk_freq):
        """The block rgmii_rx_eye, each register at its place. taps, tap_fs
        and ui_fs are constants of the build kept as registers, the one
        exception by name: the JTAG tool finds an eye by them."""
        tap_fs = input_delay_tap_fs(delay_clk_freq)
        ui_fs = round(FS_PER_S / (EYE_SAMPLES_PER_CLOCK * RGMII_CLK_FREQ))
        self.delay = CSRStorage(INPUT_DELAY_TAP_BITS, reset=rx_tap, n=EYE_N_DELAY,
                                description="The tap of all five receive lines.")
        self.taps = CSRStatus(EYE_TAPS_BITS, reset=INPUT_DELAY_TAPS, n=EYE_N_TAPS,
                              description="The number of taps.")
        self.tap_fs = CSRStatus(EVENT_COUNT_BITS, reset=tap_fs, n=EYE_N_TAP_FS,
                                description="A tap's delay in femtoseconds.")
        self.ui_fs = CSRStatus(EVENT_COUNT_BITS, reset=ui_fs, n=EYE_N_UI_FS,
                               description="The time between a clock's two samples in "
                                           "femtoseconds.")
        self.tap = CSRStatus(INPUT_DELAY_TAP_BITS, n=EYE_N_TAP,
                             description="The tap that RX_CTL's delay cell holds.")
        self.loads = CSRStatus(EVENT_COUNT_BITS, n=EYE_N_LOADS,
                               description="Loads because a line did not hold its tap.")
        self.align = CSRStorage(1, n=EYE_N_ALIGN,
                                description="The pairing: 1 shifts it by one sample.")
        self.frames = CSRStatus(EVENT_COUNT_BITS, n=EYE_N_FRAMES,
                                description="A view of eth_counters_rx_frames.")
        self.good = CSRStatus(EVENT_COUNT_BITS, n=EYE_N_GOOD,
                              description="A view of eth_counters_rx_good.")
        self.bad = CSRStatus(EVENT_COUNT_BITS, n=EYE_N_BAD,
                             description="A view: the sum of the two error counts of "
                                         "eth_counters.")
