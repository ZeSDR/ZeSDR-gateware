#
# axi_writer.py: a stream written in bursts through one of the PS's HP ports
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
# The library's AXIWriter: LiteX gives the PS's HP port as an AXIInterface
# but no master that turns a stream into bursts on it. Two sides that run
# apart: the address side sends a burst's address as soon as fewer than
# AXI_WRITER_AHEAD bursts are waiting for their answers, without waiting for
# the answer of the burst before; the data side sends a burst's words, `last`
# on the final one, once the port has taken that burst's address. Both cut the
# run by the one burst rule, so the data side knows each burst's end without a
# queue of lengths. The answers are counted and their errors gathered; the run
# is answered once the last has come. The burst rule and the channels' stages
# are axi_bursts.py's.
#
# As in the reader, the address side's next burst (its length, the words
# left after it, where the burst after it starts, whether any word is
# left) is in registers, computed in the clock after the run's address or
# its words left changed; in that clock no address goes out. So the
# address's step loads registers and adds nothing in the path of the
# handshake, and the command reaches no arithmetic in the clock it is
# taken (ARCH-062).

from migen import If, Module, Signal

from litex.soc.interconnect import stream
from litex.soc.interconnect.axi import RESP_OKAY

from bitqan.common.axi_bursts import (AXI_ADDRESS_BITS, AXI_BLOCK_BITS, AXI_BURST_WORDS,
                                      AXI_CMD, AXI_RUN_BITS, AXI_WORD_SIZE, AXI_WRITE_DATA,
                                      AXI_WRITE_DONE, address_word, burst_words, next_block,
                                      port_stage)

# The bursts whose addresses may be out before their answers have come.
# With n out, a word a clock holds while each answer comes within about
# 16 (n - 1) clocks of its burst's last word. The PS's port takes 8 at least
# (UG585 v1.8.1, 5.3.1).
AXI_WRITER_AHEAD = 4


class AXIWriter(Module):
    """Runs of 32-bit words written in bursts through an AXI3 port.

    axi: the port's litex AXIInterface (32-bit data); the writer uses its
         `aw`, `w` and `b` channels, each through a full register stage.

    Streams, all in sys:
      cmd   sink, AXI_CMD (`address` 32, `words` 16): one run, `words`
            words from `address`, a multiple of 4. Taken when the run
            before is done.
      data  sink, AXI_WRITE_DATA (`data` 32, `be` 4): the run's words in
            order, each with its byte strobes; `last` is not read.
      done  source, AXI_WRITE_DONE (`error` 1): one word per run, a frame
            of its own, when its last answer has come; `error` if any
            answer was not OKAY. A run of 0 words is answered at once and
            touches no memory.

    Up to AXI_WRITER_AHEAD bursts are out at once; a burst's words go only
    once the port has taken its address. Every source is driven from
    registers and every sink's `ready` from registers (IF-002).
    Registers: none. Reset: idle; the top level resets it only with the PS
    (ARCH-005).
    """

    def __init__(self, axi):
        """Builds the writer; the parameter is the class's."""
        self.cmd = stream.Endpoint(AXI_CMD)
        self.data = stream.Endpoint(AXI_WRITE_DATA)
        self.done = stream.Endpoint(AXI_WRITE_DONE)

        # The port's channels, each through its stage (IF-002).
        aw = port_stage(self, axi.aw, to_port=True)
        w = port_stage(self, axi.w, to_port=True)
        b = port_stage(self, axi.b, to_port=False)

        # The run: whether it is under way, and any answer not OKAY. The
        # address side: where its next burst starts, the words not yet
        # asked for. The data side: the next word's place in its 64-byte
        # block, all the burst rule reads of an address, and the words not
        # yet sent.
        running = Signal()
        error = Signal(reset_less=True)
        address = Signal(AXI_ADDRESS_BITS, reset_less=True)
        left = Signal(AXI_RUN_BITS, reset_less=True)
        offset = Signal(AXI_BLOCK_BITS, reset_less=True)
        words_left = Signal(AXI_RUN_BITS, reset_less=True)

        # What is out: the bursts whose answer has not come, and of them
        # those the port has taken whose words have not gone. Both are at
        # most AXI_WRITER_AHEAD.
        out = Signal(max=AXI_WRITER_AHEAD + 1)
        addressed = Signal(max=AXI_WRITER_AHEAD + 1)

        # A run is taken when the one before is answered; one of 0 words
        # is answered at once.
        taken_cmd = Signal()
        self.comb += [
            self.cmd.ready.eq(~running & ~self.done.valid),
            taken_cmd.eq(self.cmd.valid & self.cmd.ready),
        ]
        self.sync += If(taken_cmd,
            address.eq(self.cmd.address),
            left.eq(self.cmd.words),
            offset.eq(self.cmd.address[:AXI_BLOCK_BITS]),
            words_left.eq(self.cmd.words),
            error.eq(0),
            running.eq(self.cmd.words != 0),
        )

        # The address side's next burst: its words, the run's words left
        # after it and where the burst after it starts, and whether the
        # run has words left at all (`more`), a clock behind the address
        # and the words left: `settled` is low in the clock after either
        # changed.
        length = Signal(max=AXI_BURST_WORDS + 1, reset_less=True)
        rest = Signal(AXI_RUN_BITS, reset_less=True)
        boundary = Signal(AXI_ADDRESS_BITS, reset_less=True)
        settled = Signal()
        more = Signal(reset_less=True)
        cut = Signal(max=AXI_BURST_WORDS + 1)
        self.comb += cut.eq(burst_words(address, left))
        self.sync += [
            length.eq(cut),
            more.eq(left != 0),
            rest.eq(left - cut),
            boundary.eq(next_block(address)),
        ]

        # The address side: a burst's address, to the next 64-byte
        # boundary at most, while its length is settled and fewer than
        # AXI_WRITER_AHEAD are out.
        # Only a run under way has an address: `left` has no reset, and
        # `running` makes the writer idle after one (RST-002).
        asked = Signal()
        self.comb += [
            aw.valid.eq(running & settled & more & (out < AXI_WRITER_AHEAD)),
            *address_word(aw, address, length),
            asked.eq(aw.valid & aw.ready),
        ]
        self.sync += [
            If(asked,
                address.eq(boundary),
                left.eq(rest),
            ),
            settled.eq(~asked & ~taken_cmd),
        ]

        # The data side: the address before its data, so a word goes only while
        # a burst the port has taken has words to come; its burst ends where
        # the address side's did, by the same rule.
        sent, closed = Signal(), Signal()
        self.comb += [
            w.valid.eq(self.data.valid & (addressed != 0)),
            self.data.ready.eq(w.ready & (addressed != 0)),
            w.data.eq(self.data.data),
            w.strb.eq(self.data.be),
            w.last.eq(burst_words(offset, words_left) == 1),
            sent.eq(w.valid & w.ready),
            closed.eq(sent & w.last),
        ]
        self.sync += If(sent,
            offset.eq(offset + AXI_WORD_SIZE),
            words_left.eq(words_left - 1),
        )

        # The answers, taken in every clock, their errors gathered.
        answered = Signal()
        self.comb += [b.ready.eq(1), answered.eq(b.valid)]
        self.sync += If(answered & (b.resp != RESP_OKAY), error.eq(1))

        # The counts of what is out. An address counts as taken when the
        # port has taken it from the address stage, not when the stage
        # took it from the writer.
        taken = Signal()
        self.comb += taken.eq(axi.aw.valid & axi.aw.ready)
        self.sync += [
            out.eq(out + asked - answered),
            addressed.eq(addressed + taken - closed),
        ]

        # The run's one answer, a frame of one word, with the answer of its
        # last burst: every burst asked for, and this the one still out.
        self.comb += [self.done.error.eq(error), self.done.last.eq(1)]
        self.sync += [
            If(taken_cmd & (self.cmd.words == 0), self.done.valid.eq(1)),
            If(answered & (out == 1) & (left == 0),
                running.eq(0),
                self.done.valid.eq(1),
            ),
            If(self.done.valid & self.done.ready, self.done.valid.eq(0)),
        ]
