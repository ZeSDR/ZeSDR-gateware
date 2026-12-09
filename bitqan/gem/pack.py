#
# pack.py: Pack, runs of bytes packed into the words of a frame stream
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
# Linux's MAC's Pack: runs of bytes, each at any lane of its word and of any
# length, packed into the full words of a frame stream, but for a frame's last.
# Upstream's converters take whole words. RxDma uses it for the receive buffer
# offset, Segment on the transmit side.
#
# Up to four bytes wait in `held` for what follows: a full word is not let
# go before a further byte comes, so it can still become a frame's last,
# and no word with `be` 0 ever leaves. A frame without a byte gives no
# word at all. A last run that completes a full word and brings more
# leaves its rest in the next clock (`rest`), in which the sink takes
# nothing.

from migen import Array, Cat, If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.gem import layouts as gem
from bitqan.net import frame as net


class Pack(LiteXModule):
    """Runs of bytes into the words of a frame stream.

    Streams, all in sys:
      sink    gem.pack_run: `count` bytes from lane `skip` on, `skip` +
              `count` at most 4, `error` to taint the frame, `last` with
              its last run (which may have no byte), the fact `fill` with
              the last run. A forward register stage takes it, so that
              no path of its sender reaches the packing (ARCH-062);
              `ready` falls while that stage holds a run the packing does
              not take: while the source's stage is full and in the clock
              of a rest.
      source  gem.packed: full words but for a frame's last, whose `be`
              names its bytes; bytes `be` does not name are 0. `error`
              and `fill` with the last word. A full register stage; its
              sink may hold any word.
    Signals:
      idle    out, a register: nothing of a frame was in it in the clock
              before (no run taken at the sink, none in the sink's stage,
              no byte held, no rest owed, the source's stage empty).
    Registers: none of the bus. Clock domain: sys.
    """

    def __init__(self):
        """Builds the packer."""
        self.sink = stream.Endpoint(gem.pack_run)
        self.source = stream.Endpoint(gem.packed)
        self.idle = Signal(reset=1)

        # The forward register stage at the sink: the packing below reads
        # its runs from a register (ARCH-062).
        self.input = stream.Buffer(gem.pack_run, pipe_valid=True)
        self.comb += self.sink.connect(self.input.sink)
        sink = self.input.source

        # IF-002: the full register stage at the source.
        self.stage = stage = stream.Buffer(gem.packed, pipe_valid=True, pipe_ready=True)
        self.comb += stage.source.connect(self.source)

        # The bytes that wait (the first in lane 0, the lanes above them
        # 0), how many they are, whether a run of the frame came with
        # `error`, and a last word still owed with its fact. `held` is
        # ORed into the next word, so it is state and has its reset with
        # `amount` (RST-001).
        held = Signal(net.NET_DATA_BITS)
        amount = Signal(max=net.NET_WORD_SIZE + 1)
        bad = Signal()
        rest = Signal()
        rest_fill = Signal(reset_less=True)

        # The run's bytes behind the held ones: the word turned by `amount`
        # less `skip` lanes puts the run's first byte into lane `amount`,
        # its next ones after it; then each lane of the two words the bytes
        # can fill takes the turned word's byte where the run reaches it,
        # else 0: one selection of four a bit and one gate a lane
        # (RES-001). A run's bytes lie in its word: `skip` + `count` is at
        # most 4.
        turn = Signal(net.NET_LANE_BITS)
        turned = Signal(net.NET_DATA_BITS)
        both = Signal(2 * net.NET_DATA_BITS)
        n = Signal(max=2 * net.NET_WORD_SIZE + 1)
        self.comb += [
            turn.eq(amount - sink.skip),
            turned.eq(Array(Cat(sink.data, sink.data)[8 * (net.NET_WORD_SIZE - k):]
                            for k in range(net.NET_WORD_SIZE))[turn]),
            n.eq(amount + sink.count),
        ]
        for place in range(2 * net.NET_WORD_SIZE):
            lane = place % net.NET_WORD_SIZE
            byte = turned[8 * lane:8 * lane + 8]
            reached = Signal(name=f"reached{place}")
            self.comb += reached.eq((place >= amount) & (place < n))
            held_byte = held[8 * place:8 * place + 8] if place < net.NET_WORD_SIZE else 0
            self.comb += both[8 * place:8 * place + 8].eq(held_byte | Mux(reached, byte, 0))

        # A run is taken while the stage has room and no rest is owed.
        take = Signal()
        more = Signal()             # The run brings a full word and more.
        self.comb += [
            sink.ready.eq(stage.sink.ready & ~rest),
            take.eq(sink.valid & sink.ready),
            more.eq(n > net.NET_WORD_SIZE),
        ]

        # What enters the stage: the rest owed; or a full word when the
        # run brings more than one; or the frame's last word when its last
        # run leaves 1 to 4 bytes.
        self.comb += If(rest,
            stage.sink.valid.eq(1),
            stage.sink.last.eq(1),
            stage.sink.data.eq(held),
            stage.sink.be.eq(stream.byte_mask(amount, net.NET_WORD_SIZE)),
            stage.sink.error.eq(bad),
            stage.sink.fill.eq(rest_fill),
        ).Elif(sink.valid & (more | (sink.last & (n != 0))),
            stage.sink.valid.eq(1),
            stage.sink.data.eq(both[:net.NET_DATA_BITS]),
            If(more,
                stage.sink.be.eq(net.NET_ALL_LANES),
            ).Else(
                stage.sink.last.eq(1),
                stage.sink.be.eq(stream.byte_mask(n, net.NET_WORD_SIZE)),
                stage.sink.error.eq(bad | sink.error),
                stage.sink.fill.eq(sink.fill),
            ),
        )

        # What waits after a taken run: the bytes beyond a full word that
        # left, or all of them; nothing after a last run, unless a rest is
        # owed. `bad` keeps a run's error to the frame's end.
        self.sync += [
            If(rest & stage.sink.ready,
                rest.eq(0),
                held.eq(0),
                amount.eq(0),
                bad.eq(0),
            ),
            If(take,
                If(more,
                    held.eq(both[net.NET_DATA_BITS:]),
                    amount.eq(n - net.NET_WORD_SIZE),
                ).Else(
                    held.eq(both[:net.NET_DATA_BITS]),
                    amount.eq(n),
                ),
                bad.eq(bad | sink.error),
                If(sink.last,
                    If(more,
                        rest.eq(1),
                        rest_fill.eq(sink.fill),
                    ).Else(
                        held.eq(0),
                        amount.eq(0),
                        bad.eq(0),
                    ),
                ),
            ),
        ]

        # `idle`: nothing of a frame was in it in the clock before; a run
        # in the sink's stage, or taken into it, is a run taken.
        self.sync += self.idle.eq((amount == 0) & ~take & ~rest & ~stage.source.valid &
                                  ~sink.valid & ~(self.sink.valid & self.sink.ready))
