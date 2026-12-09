#
# wishbone_stage.py: a register stage in a Wishbone bus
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
# The library's WishboneStage: LiteX has a register stage for a stream and
# for its CSR bridge, none for a Wishbone bus itself. One sits behind the
# register bus's one master, the PS (ARCH-050), so that the master's address
# logic and the bus's arbiter and decoder are never one path (REG-002).

from migen import If, Module, Signal


class WishboneStage(Module):
    """A register stage between a Wishbone master and the bus behind it.

    A request of `master`'s side (`cyc` and `stb`, with `adr`, `dat_w`,
    `sel` and `we`) is taken into registers and offered on `slave`'s side
    from the next clock on, held until its answer; the answer (`ack` or
    `err`, with `dat_r`) goes back through registers the same way. An
    access takes two clocks longer than without the stage. Classic cycles
    only: one access at a time, `cti` and `bte` left 0.

    master: the bus towards the master (wishbone.Interface): this stage is
            its slave.
    slave:  the bus towards the slaves (wishbone.Interface): this stage is
            its master. Same widths as `master`.

    Clock domain: sys. No register of the bus's own.
    """

    def __init__(self, master, slave):
        """Builds the stage; the parameters are the class's."""
        busy = Signal()                     # A request is on the slaves' side.

        # The answer: back to the master through registers, for one clock;
        # the request then leaves the slaves' side.
        self.sync += [
            master.ack.eq(0),
            master.err.eq(0),
            If(busy,
                If(slave.ack | slave.err,
                    busy.eq(0),
                    slave.cyc.eq(0),
                    slave.stb.eq(0),
                    master.ack.eq(slave.ack),
                    master.err.eq(slave.err),
                    master.dat_r.eq(slave.dat_r),
                ),
            # A request: taken into registers, unless it is the one whose
            # answer the master sees in this clock.
            ).Elif(master.cyc & master.stb & ~master.ack & ~master.err,
                busy.eq(1),
                slave.cyc.eq(1),
                slave.stb.eq(1),
                slave.adr.eq(master.adr),
                slave.dat_w.eq(master.dat_w),
                slave.sel.eq(master.sel),
                slave.we.eq(master.we),
            ),
        ]
