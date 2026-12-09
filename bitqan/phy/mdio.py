#
# mdio.py: whole MDIO frames, for the registers and for the PHY's set-up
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
# MDIOMaster (its registers, "mdio"; the frame, "The MDIO frame"): one whole
# MDIO frame at a time, IEEE 802.3's clauses 22 and 45, at an MDC of at most
# 2.5 MHz. A frame is 64 bits, sent the most significant first:
#
#   63 to 32  preamble, all ones       22 to 18  register, or device
#   31 to 30  start: 01, clause 45 00  17 to 16  turnaround: a write 10;
#   29 to 28  opcode                             a read releases MDIO
#   27 to 23  PHY address              15 to 0   data
#
# A frame of PHYSetup's request goes first; the registers' frame starts
# only when no request is offered and the set-up is done, so that no
# access of a tool through registers 13 and 14 is cut in two by the
# set-up's. The JTAG tool reads the block by name (ARCH-053): it writes
# data or addr, then op, then 1 to ctrl, and reads ctrl until bit 0 is 0;
# then it reads data.
#
# mdc, o and oe come from one rank of registers and change on the same
# edge of sys. MDC stands low and MDIO is released whenever no frame runs.

from math import ceil
from types import SimpleNamespace

from migen import C, Cat, If, Mux, Record, Replicate, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream
from litex.soc.interconnect.csr import CSRField, CSRStatus, CSRStorage

from bitqan.common.raw_csr import RawCSR
from bitqan.phy.layouts import (MDIO_DATA_BITS, MDIO_OP_BITS, mdio_op, mdio_reply,
                                mdio_request, setup)

# MDC at most, the standard's limit.
MDIO_MDC_FREQ = 2.5e6

# The frame: its bits, the preamble's, the start bits of either clause, the
# turnaround a write sends, and the first bit a read leaves to the PHY.
MDIO_FRAME_BITS = 64
MDIO_PREAMBLE_BITS = 32
MDIO_START_C22 = 0b01
MDIO_START_C45 = 0b00
MDIO_TURNAROUND = 0b10
MDIO_RELEASED_FROM = 17

# What `op` asks: bit 11, the opcode's upper bit, is a read in both
# clauses; clause 45's opcode 00 is an address frame.
MDIO_OP_READ = 11
MDIO_C45_ADDRESS = 0b00

# The registers' places in the block mdio.
MDIO_N_DATA, MDIO_N_ADDR, MDIO_N_OP, MDIO_N_CTRL, MDIO_N_SETUP_STATUS = range(5)

# The fields of mdio_op and of mdio_setup_status, described.
MDIO_OP_DESCRIPTIONS = {
    "reg": "The register (clause 22) or the device (clause 45).",
    "phy": "The PHY's address.",
    "opcode": "Clause 22: 10 read, 01 write. Clause 45: 00 address, 01 write, 11 read, "
              "10 read and step.",
    "clause45": "1: a clause 45 frame (start bits 00).",
}
MDIO_SETUP_FIELDS = [
    ("done", 1, 0, "The set-up has run."),
    ("restarted", 1, 1, "A bit of the advertisement was missing: both were set and "
                        "auto-negotiation restarted."),
    ("no_phy", 1, 2, "The PHY did not answer (a read gave all ones)."),
    ("eee_adv", MDIO_DATA_BITS, 16, "The EEE advertisement as it was found."),
]
MDIO_SETUP_STATUS_BITS = 32


class MDIOMaster(LiteXModule):
    """Whole MDIO frames, one at a time, in sys.

    Parameters:
        pads:         the board's `eth` pads: `mdc`.
        sys_clk_freq: the frequency of sys; MDC's half period is
                      ceil(sys_clk_freq / 5 MHz) clocks, 25 at 125 MHz.

    Signals:
        pads.mdc (1, out): MDC, a register's output; low while no frame
                      runs.
        o, oe (1 each, out, sys): MDIO's level and its drive enable,
                      registers; to the pad's three-state buffer.
        i (1, in, sys): MDIO's pin, behind row 7's crossing.
        setup (record setup, in, sys): PHYSetup's state, shown in
                      mdio_setup_status; `done` low holds the registers'
                      frames back.

    Streams:
        request (mdio_request, in, sys): a frame PHYSetup asks for; taken in
                      a clock in which the master is idle, its `ready` a
                      register. The frame starts in the clock after.
        reply (mdio_reply, out, sys): one word when a frame of `request` has
                      ended, a read's value; never waits.

    Registers (the block mdio): data (0), addr (1), op (2), ctrl (3),
    setup_status (4). Clock domain: sys. A frame is 64 x 2 x half clocks,
    25.6 us at 125 MHz.
    """

    def __init__(self, pads, sys_clk_freq):
        """Builds the master; the parameters are the class's."""
        self.o = Signal()
        self.oe = Signal()
        self.i = Signal()
        self.setup = Record(setup)
        self.request = stream.Endpoint(mdio_request)
        self.reply = stream.Endpoint(mdio_reply)
        self._registers()

        # The frame under way: whose, a read or not, its bits from 63 down
        # to 0, the phase of MDC and the clocks of the phase.
        f = SimpleNamespace(
            half=ceil(sys_clk_freq / (2 * MDIO_MDC_FREQ)),
            busy=Signal(),
            idle=Signal(reset=1),           # request.ready, a register.
            owner=Signal(),                 # 1: a request's frame.
            read=Signal(),
            frame=Signal(MDIO_FRAME_BITS, reset_less=True),
            bit=Signal(max=MDIO_FRAME_BITS),
            high=Signal(),
            rdata=Signal(MDIO_DATA_BITS, reset_less=True),
            pending=Signal())
        f.count = Signal(max=f.half)
        self._owner(f)
        self._word(f)
        self._run(f)
        self.comb += [
            pads.mdc.eq(f.high),
            self.o.eq(f.frame[MDIO_FRAME_BITS - 1]),
        ]

        # The set-up's record, shown as it is.
        self.comb += [getattr(self.setup_status.fields, name).eq(getattr(self.setup, name))
                      for name, *_ in MDIO_SETUP_FIELDS]

    def _owner(self, f):
        """Whose frame: a request offered goes first; else a pending start
        of the registers once the set-up is done. Adds `take` and
        `start_registers` to `f`."""
        request = self.request
        f.take = Signal()
        f.start_registers = Signal()
        self.comb += [
            request.ready.eq(f.idle),
            f.take.eq(request.valid & request.ready),
            f.start_registers.eq(request.ready & (request.valid == 0) & f.pending &
                                 self.setup.done),
            self.ctrl.w.eq(f.pending | (f.busy & (f.owner == 0))),
        ]

        # The registers' start: a written 1 sets `pending`, unless a frame
        # of the registers already waits or runs (REG-002: the strobe
        # reaches the frame through a register).
        self.sync += If(self.ctrl.re & self.ctrl.r[0] & (self.ctrl.w == 0),
            f.pending.eq(1),
        ).Elif(f.start_registers,
            f.pending.eq(0),
        )

    def _word(self, f):
        """The frame's word, from `op` and 16 bits of payload: a request's
        data; of the registers, addr for a clause 45 address frame and
        data otherwise. Adds `op` and `word` to `f`."""
        f.op = op = Record(mdio_op)
        registers_payload = Signal(MDIO_DATA_BITS)
        payload = Signal(MDIO_DATA_BITS)
        self.comb += [
            op.raw_bits().eq(Mux(f.take, self.request.op, self.op.storage)),
            If(op.clause45 & (op.opcode == MDIO_C45_ADDRESS),
                registers_payload.eq(self.addr.storage),
            ).Else(
                registers_payload.eq(self.data.storage),
            ),
            If(f.take, payload.eq(self.request.data)).Else(payload.eq(registers_payload)),
        ]
        start_bits = Signal(2)
        self.comb += If(op.clause45, start_bits.eq(MDIO_START_C45)).Else(
            start_bits.eq(MDIO_START_C22))
        f.word = Cat(payload, C(MDIO_TURNAROUND, 2), op.reg, op.phy, op.opcode, start_bits,
                     Replicate(1, MDIO_PREAMBLE_BITS))

    def _run(self, f):
        """The frame: started in the clock after it is taken; a bit is MDC
        low for `half` clocks, then high for `half`; MDIO shows the top
        bit and the frame shifts when MDC falls; a read takes `i` in the
        clock that raises MDC for its last 16 bits, and releases MDIO from
        the turnaround on."""
        reply = self.reply
        self.sync += [
            reply.valid.eq(0),
            self.data.we.eq(0),
            If(f.take | f.start_registers,
                f.busy.eq(1),
                f.idle.eq(0),
                f.owner.eq(f.take),
                f.read.eq(f.op.raw_bits()[MDIO_OP_READ]),
                f.frame.eq(f.word),
                f.bit.eq(MDIO_FRAME_BITS - 1),
                f.high.eq(0),
                f.count.eq(0),
                self.oe.eq(1),
            ).Elif(f.busy & (f.count != f.half - 1),
                f.count.eq(f.count + 1),
            ).Elif(f.busy & (f.high == 0),
                f.count.eq(0),
                f.high.eq(1),
                If(f.read & (f.bit < MDIO_DATA_BITS), f.rdata.eq(Cat(self.i, f.rdata))),
            ).Elif(f.busy & (f.bit != 0),
                f.count.eq(0),
                f.high.eq(0),
                f.bit.eq(f.bit - 1),
                f.frame.eq(f.frame << 1),
                self.oe.eq((f.read == 0) | (f.bit > MDIO_RELEASED_FROM + 1)),
            ).Elif(f.busy,
                # The end, when MDC falls behind bit 0: a request's value
                # on `reply`, a registers' read into data.
                f.high.eq(0),
                f.busy.eq(0),
                f.idle.eq(1),
                self.oe.eq(0),
                If(f.owner,
                    reply.valid.eq(1),
                    reply.data.eq(f.rdata),
                ).Elif(f.read,
                    self.data.we.eq(1),
                    self.data.dat_w.eq(f.rdata),
                ),
            ),
        ]

    def _registers(self):
        """The block mdio, each register at its place."""
        self.data = CSRStorage(MDIO_DATA_BITS, write_from_dev=True, n=MDIO_N_DATA,
                               description="The value a write frame sends. When a read frame "
                                           "of the registers ends, the value read.")
        self.addr = CSRStorage(MDIO_DATA_BITS, n=MDIO_N_ADDR,
                               description="The register address a clause 45 address frame "
                                           "sends.")
        self.op = CSRStorage(MDIO_OP_BITS, n=MDIO_N_OP,
                             description="The frame to run, taken when the frame starts.",
                             fields=[CSRField(name, size=width,
                                              description=MDIO_OP_DESCRIPTIONS[name])
                                     for name, width in mdio_op])
        self.ctrl = RawCSR(1, "ctrl", "A write of 1 asks for the frame; reads 1 while that "
                                      "frame waits or runs, 0 when it has ended.", "raw",
                           n=MDIO_N_CTRL)
        self.setup_status = CSRStatus(MDIO_SETUP_STATUS_BITS, n=MDIO_N_SETUP_STATUS,
                                      description="PHYSetup's record, as it is.",
                                      fields=[CSRField(name, size=size, offset=offset,
                                                       description=text)
                                              for name, size, offset, text in MDIO_SETUP_FIELDS])
