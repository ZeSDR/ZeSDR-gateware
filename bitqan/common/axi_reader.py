#
# axi_reader.py: a stream read in bursts through one of the PS's HP ports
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
# The library's AXIReader: LiteX gives the PS's HP port as an AXIInterface
# but no master that reads bursts from it into a stream. Up to `ahead` bursts'
# addresses are out at once, so that the memory's latency does not set the
# rate; an address is sent only when the reader's own queue has room for all
# its words, so the port's read data never waits. The burst rule and the
# channels' stages are axi_bursts.py's.
#
# The queue is the library's Queue in LUT RAM, of 16 words a burst ahead,
# with `ahead` 1 too. Its output is the queue's register stage.
#
# The next burst's length, the words left after it, where the burst after
# it starts and whether any word is left are registers, computed in the
# clock after the run's address or its words left changed; in that clock
# no address goes out. Whether the next burst fits in the queue is a
# register beside its length. So the cut at the 64-byte boundary, the
# room in the queue, the count's addition and the address's step are each
# a path of their own, within sys's limit of logic levels (ARCH-062).

from migen import If, Module, Mux, Signal

from litex.soc.interconnect import stream
from litex.soc.interconnect.axi import RESP_OKAY

from bitqan.common.queue import Queue
from bitqan.common.axi_bursts import (AXI_ADDRESS_BITS, AXI_BURST_WORDS, AXI_CMD, AXI_READ_DATA,
                                      AXI_RUN_BITS, address_word, block_words, burst_words,
                                      next_block, port_stage)

# The bursts that may be out at once.
AXI_READER_AHEAD_MAX = 4


class AXIReader(Module):
    """Runs of 32-bit words read in bursts through an AXI3 port.

    axi:   the port's litex AXIInterface (32-bit data); the reader uses its
           `ar` and `r` channels, each through a full register stage.
    ahead: the bursts whose addresses may be out before their words have
           come, 1 to 4. The reader holds `ahead` bursts' words.

    Streams, all in sys:
      cmd   sink, AXI_CMD (`address` 32, `words` 16): one run, `words`
            words from `address`, a multiple of 4. Taken when every word
            of the run before has come; a run of 0 words is taken at once
            and touches no memory.
      data  source, AXI_READ_DATA (`data` 32, `error` 1): the run's words
            in order, `last` with its last word, `error` with a word whose
            answer was not OKAY. Its sink may hold any word.

    Every source is driven from registers and every sink's `ready` from
    registers (IF-002). Registers: none. Reset: idle; the top level
    resets it only with the PS (ARCH-005).
    """

    def __init__(self, axi, ahead):
        """Builds the reader; the parameters are the class's. Raises
        ValueError for an `ahead` outside 1 to 4."""
        if not 1 <= ahead <= AXI_READER_AHEAD_MAX:
            raise ValueError(f"ahead is 1 to {AXI_READER_AHEAD_MAX}")
        depth = ahead * AXI_BURST_WORDS
        self.cmd = stream.Endpoint(AXI_CMD)
        self.data = stream.Endpoint(AXI_READ_DATA)

        # The port's channels, each through its stage (IF-002), and the
        # queue of the words that are out.
        ar = port_stage(self, axi.ar, to_port=True)
        r = port_stage(self, axi.r, to_port=False)
        self.submodules.queue = queue = Queue(AXI_READ_DATA, depth, "lut")
        self.comb += queue.source.connect(self.data)

        # The run: where its next burst starts, the words not yet asked
        # for, the words not yet come; whether a run is under way.
        address = Signal(AXI_ADDRESS_BITS, reset_less=True)
        left = Signal(AXI_RUN_BITS, reset_less=True)
        coming = Signal(AXI_RUN_BITS, reset_less=True)
        running = Signal()

        # The next burst's words, the run's words left after it and where
        # the burst after it starts, and whether the run has words left at
        # all (`more`), a clock behind the address and the words left:
        # `settled` is low in the clock after either changed.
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

        # What is out: the bursts asked for whose last word has not come,
        # and the words asked for that have not left by `data`.
        bursts = Signal(max=ahead + 1)
        held = Signal(max=depth + 1)

        # A run is taken when the one before has come whole; one of 0
        # words is done with that.
        taken = Signal()
        self.comb += [
            self.cmd.ready.eq(~running),
            taken.eq(self.cmd.valid & self.cmd.ready),
        ]
        self.sync += If(taken,
            address.eq(self.cmd.address),
            left.eq(self.cmd.words),
            coming.eq(self.cmd.words),
            running.eq(self.cmd.words != 0),
        )

        # A burst's address goes out while its length is settled, fewer
        # than `ahead` are out and the queue has room for all its words
        # (`fits`, below, from registers). Only a run under way has an
        # address: `left` has no reset, and `running` makes the reader
        # idle after one (RST-002).
        asked = Signal()
        fits = Signal()
        self.comb += [
            ar.valid.eq(running & settled & more & (bursts < ahead) & fits),
            *address_word(ar, address, length),
            asked.eq(ar.valid & ar.ready),
        ]
        self.sync += [
            If(asked,
                address.eq(boundary),
                left.eq(rest),
            ),
            settled.eq(~asked & ~taken),
        ]

        # Its words into the queue, the run's last one marked.
        came = Signal()
        self.comb += [
            queue.sink.valid.eq(r.valid),
            queue.sink.data.eq(r.data),
            queue.sink.error.eq(r.resp != RESP_OKAY),
            queue.sink.last.eq(coming == 1),
            r.ready.eq(queue.sink.ready),
            came.eq(r.valid & r.ready),
        ]
        self.sync += If(came,
            coming.eq(coming - 1),
            If(coming == 1, running.eq(0)),
        )

        # The count of what is out. `held`'s two next values, with a burst
        # asked for and without, are made side by side and chosen by
        # `asked` last, so that the address's handshake and the count's
        # addition are not one path (ARCH-062).
        left_queue = Signal()
        held_asked = Signal(max=depth + AXI_BURST_WORDS + 1)
        held_kept = Signal(max=depth + 1)
        self.comb += [
            left_queue.eq(self.data.valid & self.data.ready),
            held_asked.eq(held + length - left_queue),
            held_kept.eq(held - left_queue),
        ]
        self.sync += [
            bursts.eq(bursts + asked - (came & r.last)),
            held.eq(Mux(asked, held_asked, held_kept)),
        ]

        # Whether the queue has room for the next burst, from registers:
        # the count's next value with the burst's words, which `length`
        # takes in the same clock. Where a burst is asked for, the run is
        # not settled in the next clock and `fits` is read by nothing, so
        # the count's next value is taken without one. The words are the
        # run's words left or those to the 64-byte boundary, the fewer
        # (burst_words()); each sum is compared on its own and the
        # comparison of the two chooses. The words left are taken only
        # when they are the fewer, below 16, so their low bits suffice. A
        # word leaving by `data` chooses between two comparisons, last. So
        # the cut, the room's comparison, the handshake, the count's
        # addition and the address's step are not one path (ARCH-062).
        to_boundary = block_words(address)
        short = Signal(reset_less=True)
        fit_left = Signal(reset_less=True)
        fit_boundary = Signal(reset_less=True)
        self.comb += fits.eq(Mux(short, fit_left, fit_boundary))
        self.sync += [
            short.eq(left < to_boundary),
            fit_left.eq(fit_after(held + left[:len(length)], left_queue, depth)),
            fit_boundary.eq(fit_after(held + to_boundary, left_queue, depth)),
        ]


def fit_after(words, leaving, depth):
    """Whether `words` less the word `leaving` are at most `depth`: two
    comparisons with constants, chosen by `leaving`, so that the word
    leaving comes last in the path.

    words:   the words held and a burst's, a Migen expression.
    leaving: one word leaves in this clock, a Migen value of one bit.
    depth:   the queue's words.
    Returns a Migen expression of one bit."""
    return Mux(leaving, words <= depth + 1, words <= depth)
