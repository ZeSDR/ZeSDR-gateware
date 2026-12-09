#
# input_delay.py: InputDelay, a run-time delay tap on each line of a group
#   of inputs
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
# The library's InputDelay: an IDELAYE2 in VAR_LOAD mode on every line, all
# at one tap, in the delay group of their bank's DelayReference (ARCH-032). A
# delay in this mode starts at tap 0, not at its configured value, and can lose
# its tap; so the component loads `value` in the clock after `load`, and again
# whenever some line has not held `value` for INPUT_DELAY_WATCH_CLOCKS clocks
# while the reference is ready, pulsing `reloaded`. Nothing is loaded while the
# reference is not ready. Upstream has no component for the delay: LiteEth's
# PHYs instantiate IDELAYE2 in place. The tap's count and its size are the
# component's, for the registers that show them (input_delay_tap_fs).

from functools import reduce
from operator import or_

from migen import ClockSignal, Instance, Module, Signal
from migen.genlib.misc import WaitTimer

# The tap's width and the taps a delay has, and the clocks a line may hold
# another tap than `value` before it is loaded again.
INPUT_DELAY_TAP_BITS = 5
INPUT_DELAY_TAPS = 2**INPUT_DELAY_TAP_BITS
INPUT_DELAY_WATCH_CLOCKS = 2**16

# A tap is a period of the reference in 64 (IDELAYE2); its size is shown in
# femtoseconds. The primitive takes its reference's frequency in MHz.
INPUT_DELAY_TAPS_PER_PERIOD = 64
FS_PER_S = 10**15
HZ_PER_MHZ = 1e6


def input_delay_tap_fs(refclk_freq):
    """One tap's delay in femtoseconds, rounded: 1 / (64 refclk_freq).

    refclk_freq: the reference's frequency in Hz.
    Returns an int: 78 125 at 200 MHz."""
    return round(FS_PER_S / (INPUT_DELAY_TAPS_PER_PERIOD * refclk_freq))


class InputDelay(Module):
    """Run-time delay taps on a group of input lines, all at one tap.

    Parameters:
        lines:       the inputs, behind their input buffers.
        tap:         the tap the build's timing is analysed at, 0 to 31:
                     the primitive's IDELAY_VALUE, with which Vivado times
                     the pin group's paths. A line starts at tap 0 all the
                     same, in VAR_LOAD mode, and holds `value` once it is
                     loaded.
        refclk_freq: the reference's frequency in Hz; a tap is
                     1 / (64 refclk_freq), 78 ps at 200 MHz.
        group:       the delay group of the lines' bank, as its
                     DelayReference's.

    Signals:
        delayed (one per line, out, none): the delayed lines, for the I/O
                     cells' registers.
        value (5, in, sys):  the tap wanted, a register.
        load (1, in, sys):   high for a clock: load `value` now.
        ready (1, in, sys):  the bank's reference's RDY, crossed once into
                     sys by the block that owns the reference.
        reloaded (1, out, sys): a tap was lost and loaded again, an event
                     to count.
        held (5 per line, out, sys): the tap each line holds.

    No stream, no register. Clock domain: sys (the primitives' C).
    """

    def __init__(self, lines, tap, refclk_freq, group):
        """Builds the delays; the parameters are the class's."""
        self.value = Signal(INPUT_DELAY_TAP_BITS)
        self.load = Signal()
        self.ready = Signal()
        self.reloaded = Signal()
        self.delayed = [Signal() for _ in lines]
        self.held = [Signal(INPUT_DELAY_TAP_BITS) for _ in lines]

        # Some line holds another tap than `value`: a register behind the
        # comparison.
        differs = Signal()
        self.sync += differs.eq(reduce(or_, [held != self.value for held in self.held]))

        # The watch: a line that differs for INPUT_DELAY_WATCH_CLOCKS while
        # the reference is ready is reloaded, once; the reload restarts it.
        self.submodules.watch = WaitTimer(INPUT_DELAY_WATCH_CLOCKS)
        reload = Signal()
        self.comb += [
            self.watch.wait.eq(self.ready & differs & ~self.reloaded),
            reload.eq(self.watch.done & ~self.reloaded),
        ]

        # The load, in the clock after `load` or the watch, and only while
        # the reference is ready.
        loading = Signal()
        self.sync += [
            self.reloaded.eq(reload),
            loading.eq(self.ready & (self.load | reload)),
        ]

        # The primitives, one per line, in their bank's group.
        for line, delayed, held in zip(lines, self.delayed, self.held):
            self.specials += Instance("IDELAYE2",
                attr={("IODELAY_GROUP", group)},
                p_IDELAY_TYPE="VAR_LOAD",
                p_DELAY_SRC="IDATAIN",
                p_IDELAY_VALUE=tap,
                p_REFCLK_FREQUENCY=refclk_freq / HZ_PER_MHZ,
                p_HIGH_PERFORMANCE_MODE="TRUE",
                p_SIGNAL_PATTERN="DATA",
                p_CINVCTRL_SEL="FALSE",
                p_PIPE_SEL="FALSE",
                i_C=ClockSignal(),
                i_LD=loading,
                i_CNTVALUEIN=self.value,
                o_CNTVALUEOUT=held,
                i_IDATAIN=line,
                o_DATAOUT=delayed,
                i_CE=0,
                i_INC=0,
                i_LDPIPEEN=0,
                i_REGRST=0,
                i_CINVCTRL=0,
                i_DATAIN=0,
            )
