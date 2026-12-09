#
# delay_reference.py: DelayReference, the reference of one I/O bank's input
#   delays, with its ready level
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
# The library's DelayReference: the IDELAYCTRL primitive of one I/O bank, its
# reset held for 16 clocks of the reference's domain, its RDY brought out, and
# the bank's delay group as its IODELAY_GROUP, so that the placer copies
# nothing (ARCH-032). LiteX's S7IDELAYCTRL leaves RDY open and names no group,
# so the primitive is instantiated here, its reset counted by Migen's
# WaitTimer.

from migen import ClockSignal, Instance, Module, Signal
from migen.genlib.misc import WaitTimer

# The reference's reset after its domain's: this many clocks, as LiteX's
# S7IDELAYCTRL holds it.
DELAY_RESET_CLOCKS = 16


class DelayReference(Module):
    """The reference of one I/O bank's input delays, written for sys and
    renamed into the reference's 200 MHz domain with ClockDomainsRenamer.

    Parameters:
        group: the delay group of its bank, the primitive's IODELAY_GROUP,
               which the bank's InputDelays carry too.

    Signals:
        ready (1, out, none): the primitive's RDY, high once the reference
               has locked. Its one user crosses it into sys with a
               BitCrossing without a source domain (CDC-004).

    No stream, no register. Clock domain: the reference's.
    """

    def __init__(self, group):
        """Builds the reference; the parameter is the class's."""
        self.ready = Signal()

        # The primitive's reset, from a register: high from the domain's
        # reset until DELAY_RESET_CLOCKS clocks after it.
        self.submodules.hold = WaitTimer(DELAY_RESET_CLOCKS - 1)
        reset = Signal(reset=1)
        self.comb += self.hold.wait.eq(1)
        self.sync += reset.eq(~self.hold.done)

        # The primitive, in its bank's group.
        self.specials += Instance("IDELAYCTRL",
            attr={("IODELAY_GROUP", group)},
            i_REFCLK=ClockSignal(),
            i_RST=reset,
            o_RDY=self.ready,
        )
