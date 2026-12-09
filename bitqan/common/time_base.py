#
# time_base.py: TimeBase, the design's one count of time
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
# The library's TimeBase: a free-running count of sample instants with one
# owner, the data port (ARCH-022, REQ-IQ-002). What an instant is, one clock or
# two, the port says through `step`. Another domain reads it through a
# ValueCrossing of its width; a value that must be exact for an event is taken
# from `now` in the clock of the event and travels with its frame. The width is
# no parameter but the constant TIME_BITS (MOD-001).

from migen import If, Module, Signal

# The count's width: it does not wrap in the life of the device.
TIME_BITS = 64


class TimeBase(Module):
    """A count of instants, written for sys and renamed into the port's
    domain with ClockDomainsRenamer.

    Signals:
        step (1, in):  high in every clock that begins a new instant.
        clear (1, in): holds the count at 0; wins over `step`.
        now (TIME_BITS, out): the instant of this clock, a register; 0
                       after reset.

    No stream, no register. Clock domain: sys, renamed by its user.
    """

    def __init__(self):
        """Builds the count."""
        self.step = Signal()
        self.clear = Signal()
        self.now = Signal(TIME_BITS)

        # One more in the clock after a step; 0 while cleared.
        self.sync += If(self.clear, self.now.eq(0)).Elif(self.step, self.now.eq(self.now + 1))
