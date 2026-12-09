#
# axi_wishbone_bridge.py: an AXI port's bursts as single Wishbone accesses,
# every output a register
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
# The library's AXIWishboneBridge: the PS's GP0 as the register bus's master,
# in the place of LiteX's AXI2Wishbone (COMP-004): every output is a register
# and every decision is taken from registers (ARCH-062). One burst at a time,
# each beat one access of the bus; the next beat's address, its count and the
# address mask of a wrapping burst are registers made ahead.

from migen import Cat, If, Module, Mux, Replicate, Signal

from litex.soc.interconnect.axi import BURST_FIXED, BURST_WRAP, RESP_OKAY, RESP_SLVERR

# A burst never crosses a 4 KiB page (AXI): its address counts in the
# page's bits alone.
AXI_PAGE_BITS = 12

# The widest wrapping burst: 16 beats of 4 bytes, the mask's bits.
AXI_WRAP_BITS = 6

# The bus: 32-bit words, their bytes' place in the AXI address.
AXI_WISHBONE_WORD_BITS = 32
AXI_WISHBONE_BYTE_BITS = 2


class AXIWishboneBridge(Module):
    """An AXI slave port as a Wishbone master: each burst taken whole, one
    at a time, each beat one access of the bus, in order.

    axi: the port (LiteX's AXIInterface, AXI3 or AXI4), 32-bit data. Its
         aw, w and ar the bridge takes, b and r it offers. Bursts of
         every type (FIXED, INCR, WRAP), every length the version allows,
         and every size up to the word; a narrow write's bytes by its
         strobes. A write's words follow their address, as an AXI3 master
         without write interleaving sends them; `w.last` and `w.id` are
         not read: a burst has the beats its `len` says.
    bus: the Wishbone master (wishbone.Interface), 32-bit data, word
         addresses, classic cycles: one access at a time, held until
         `ack` or `err`. Its address is the AXI address divided by four
         (no offset); a read asks for every byte.

    The answers: a read's word with the burst's ID, `last` on its last
    beat, SLVERR for a word the bus answered with `err`; a write's one
    answer after its last beat, SLVERR if any of its beats had `err`.
    When both a read and a write wait, they take turns.

    Every signal the bridge drives, on the port and on the bus, is a
    register's output (IF-002), and every decision is taken from
    registers (ARCH-062). Clock domain: the module's, sys. No register
    of the bus's own.
    """

    def __init__(self, axi, bus):
        """Builds the bridge; the parameters are the class's."""
        assert axi.data_width == AXI_WISHBONE_WORD_BITS == len(bus.dat_w)
        assert bus.addressing == "word"
        len_bits = len(axi.ar.len)

        # The burst under way: its address, beats left after this one, its
        # ID and kind; the address step and the mask that the address
        # counts in, made as the burst is taken. Read only while a flag
        # below says a burst is under way: no reset (RST-001).
        address = Signal(len(axi.ar.addr), reset_less=True)
        left = Signal(len_bits, reset_less=True)
        last = Signal(reset_less=True)
        ident = Signal(len(axi.ar.id), reset_less=True)
        write = Signal(reset_less=True)
        step = Signal(AXI_PAGE_BITS, reset_less=True)
        mask = Signal(AXI_PAGE_BITS, reset_less=True)
        failed = Signal(reset_less=True)        # A write's beat had `err`.

        # Where the bridge stands, a flag each, at most one set: an
        # address channel's `ready` (taking a burst), w's `ready` (waiting
        # for a word), the bus's request, r's and b's `valid` (an answer
        # offered). None set: idle. `turn_write`: a write goes first when
        # both wait.
        access = Signal()
        turn_write = Signal()
        idle = Signal()
        flags = (axi.ar.ready, axi.aw.ready, axi.w.ready, access, axi.r.valid, axi.b.valid)
        self.comb += idle.eq(Cat(*flags) == 0)

        # The outputs: the answers' data and the request, registers alone.
        for signal in (axi.r.data, axi.r.resp, axi.r.last, axi.b.resp, bus.adr, bus.dat_w,
                       bus.sel):
            signal.reset_less = True
        self.comb += [
            axi.r.id.eq(ident),
            axi.b.id.eq(ident),
            bus.cyc.eq(access),
            bus.stb.eq(access),
            bus.we.eq(write),
        ]

        # The next beat's address: by the step, within the mask (a
        # wrapping burst's block; the page for an incrementing one; the
        # step 0 for a fixed one), the bits above it kept.
        low = address[:AXI_PAGE_BITS]
        following = Signal(AXI_PAGE_BITS)
        self.comb += following.eq((low & ~mask) | ((low + step) & mask))

        # The burst taken, from the channel whose `ready` was set:
        # its fields, its step and its mask.
        taken = Signal()
        chosen = {name: Signal(len(getattr(axi.ar, name))) for name in
                  ("addr", "len", "size", "burst", "id")}
        self.comb += [
            taken.eq((axi.ar.ready & axi.ar.valid) | (axi.aw.ready & axi.aw.valid)),
            *[chosen[n].eq(Mux(axi.aw.ready, getattr(axi.aw, n), getattr(axi.ar, n)))
              for n in chosen],
        ]
        size = chosen["size"][:AXI_WISHBONE_BYTE_BITS]
        wraps = chosen["burst"] == BURST_WRAP
        wrap_mask = Signal(AXI_WRAP_BITS)
        self.comb += wrap_mask.eq((chosen["len"] << size) | ((1 << size) - 1))

        self.sync += [
            # Idle: an address channel's `ready` set for one clock, a
            # write's when it is the write's turn or no read waits.
            If(idle,
                If(axi.aw.valid & (turn_write | ~axi.ar.valid),
                    axi.aw.ready.eq(1),
                    turn_write.eq(0),
                ).Elif(axi.ar.valid,
                    axi.ar.ready.eq(1),
                    turn_write.eq(1),
                ),
            ),

            # The burst taken: a write waits for its first word, a read
            # asks the bus for every byte of its first.
            If(axi.ar.ready | axi.aw.ready,
                axi.ar.ready.eq(0),
                axi.aw.ready.eq(0),
                If(taken,
                    address.eq(chosen["addr"]),
                    bus.adr.eq(chosen["addr"][AXI_WISHBONE_BYTE_BITS:]),
                    left.eq(chosen["len"]),
                    last.eq(chosen["len"] == 0),
                    ident.eq(chosen["id"]),
                    write.eq(axi.aw.ready),
                    step.eq(Mux(chosen["burst"] == BURST_FIXED, 0, 1 << size)),
                    mask.eq(Mux(wraps, wrap_mask, Replicate(1, AXI_PAGE_BITS))),
                    failed.eq(0),
                    bus.sel.eq(Replicate(1, len(bus.sel))),
                    axi.w.ready.eq(axi.aw.ready),
                    access.eq(axi.ar.ready),
                ),
            ),

            # A write's word taken: the bus asked.
            If(axi.w.ready & axi.w.valid,
                axi.w.ready.eq(0),
                bus.dat_w.eq(axi.w.data),
                bus.sel.eq(axi.w.strb),
                access.eq(1),
            ),

            # The bus's answer: the beat done, the next one's address and
            # count made; a read's word offered, a write's next word asked
            # for, or its answer offered after its last.
            If(access & (bus.ack | bus.err),
                access.eq(0),
                address[:AXI_PAGE_BITS].eq(following),
                bus.adr.eq(Cat(following[AXI_WISHBONE_BYTE_BITS:],
                               address[AXI_PAGE_BITS:])),
                left.eq(left - 1),
                last.eq(left == 1),
                If(write,
                    failed.eq(failed | bus.err),
                    If(last,
                        axi.b.valid.eq(1),
                        axi.b.resp.eq(Mux(failed | bus.err, RESP_SLVERR, RESP_OKAY)),
                    ).Else(
                        axi.w.ready.eq(1),
                    ),
                ).Else(
                    axi.r.valid.eq(1),
                    axi.r.data.eq(bus.dat_r),
                    axi.r.resp.eq(Mux(bus.err, RESP_SLVERR, RESP_OKAY)),
                    axi.r.last.eq(last),
                ),
            ),

            # A read's word taken: the next beat asked for, or idle after
            # the last.
            If(axi.r.valid & axi.r.ready,
                axi.r.valid.eq(0),
                access.eq(~axi.r.last),
            ),

            # A write's answer taken: idle.
            If(axi.b.valid & axi.b.ready,
                axi.b.valid.eq(0),
            ),
        ]
