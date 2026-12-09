#
# pack.py: the IQ stream's pack, samples of 3 bytes into words of 4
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
# The IQ stream's pack: a packet's samples, three bytes each, packed into words
# of four, lane 0 first, the mirror of the unpack; a module of the sender
# (MOD-001). Two register stages bound it (IF-002): a forward stage at the
# inlet, so that whether a sample is taken depends on the stages' registers
# alone, and a full stage at the outlet.
#
# A packet's last sample that leaves bytes for a second word is taken with
# its first: the second word, of the waiting bytes alone, goes in the next
# clock, and in that clock the next packet's first sample, which makes no
# word, is taken beside it; so a packet of S samples costs S + 4 clocks of
# the sender with its header, not S + 5. A word with `error` leaves as
# `last`, `error`, `be` 0.

from migen import Case, Cat, If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream
from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.payload_queue import PAYLOAD_LANES, PAYLOAD_SINK
from bitqan.iqstream.layouts import IQ_SAMPLE_BITS

# A lane's bits; a sample's lanes.
PACK_LANE_BITS = 8
PACK_SAMPLE_LANES = IQ_SAMPLE_BITS // PACK_LANE_BITS

# A sample at the inlet: its data, the packet's first, a closing word.
PACK_SAMPLE = EndpointDescription([("data", IQ_SAMPLE_BITS), ("begin", 1), ("error", 1)])


def _lanes(count):
    """The `be` of a word whose `count` lowest lanes hold bytes."""
    return 2**count - 1


class Pack(LiteXModule):
    """Packs a packet's samples, 3 bytes each, into words of 4.

    Streams:  `sink` (PACK_SAMPLE, in): the gate's words, a sample a word,
              `begin` with a packet's first, `last` with its last, `error`
              on a closing word; its `ready` from the stages' registers.
              `source` (PAYLOAD_SINK: `data` 32, `be` 4, `error` 1, out):
              the packed words, `last` with a packet's last; the outlet
              stage's registers.
    Registers: none of software's.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the two stages and the packing; it has no parameter."""
        self.sink = stream.Endpoint(PACK_SAMPLE)
        self.inlet = stream.Buffer(PACK_SAMPLE, pipe_valid=True, pipe_ready=False)
        self.outlet = stream.Buffer(PAYLOAD_SINK, pipe_valid=True, pipe_ready=True)
        self.source = self.outlet.source
        self.comb += self.sink.connect(self.inlet.sink)
        sample = self.inlet.source
        word = self.outlet.sink
        byte = PACK_LANE_BITS

        # The bytes that wait for their word, 0 to 3, and whether they are
        # a packet's end, its last word still to go.
        have = Signal(2)
        waiting = Signal(IQ_SAMPLE_BITS, reset_less=True)
        tail = Signal()

        # The word made of the waiting bytes and the sample's, by `have`;
        # what waits after it; whether it ends the packet; whether a word
        # is made; whether the sample is taken.
        data = Signal(len(word.data))
        rest = Signal(len(waiting))
        be = Signal(PAYLOAD_LANES)
        last = Signal()
        makes = Signal()
        takes = Signal()
        early = Signal()
        self.comb += [
            early.eq(sample.valid & ~sample.last & ~sample.error),
            If(tail,
                data.eq(waiting), be.eq(Mux(have == 2, _lanes(2), _lanes(1))), last.eq(1),
                makes.eq(1), takes.eq(early),
            ).Elif(sample.error,
                last.eq(1), makes.eq(sample.valid), takes.eq(1),
            ).Else(Case(have, {
                0: [data.eq(sample.data), be.eq(_lanes(PACK_SAMPLE_LANES)), last.eq(1),
                    rest.eq(sample.data), makes.eq(sample.valid & sample.last), takes.eq(1)],
                3: [data.eq(Cat(waiting, sample.data[:byte])), be.eq(_lanes(PAYLOAD_LANES)),
                    rest.eq(sample.data[byte:]), makes.eq(sample.valid), takes.eq(1)],
                2: [data.eq(Cat(waiting[:2 * byte], sample.data[:2 * byte])),
                    be.eq(_lanes(PAYLOAD_LANES)), rest.eq(sample.data[2 * byte:]),
                    makes.eq(sample.valid), takes.eq(1)],
                1: [data.eq(Cat(waiting[:byte], sample.data)), be.eq(_lanes(PAYLOAD_LANES)),
                    last.eq(sample.last), makes.eq(sample.valid), takes.eq(1)],
            })),
        ]

        # The word into the outlet stage; the sample taken with it, or at
        # once when it makes none.
        enters = Signal()
        self.comb += [
            word.valid.eq(makes),
            word.data.eq(data),
            word.be.eq(be),
            word.error.eq(sample.error & ~tail),
            word.last.eq(last),
            enters.eq(word.valid & word.ready),
            sample.ready.eq(takes & Mux(makes, enters, 1)),
        ]

        # The state after a word, or after a sample that makes none. After
        # a `last` nothing waits but the next packet's first sample.
        taken = Signal()
        self.comb += taken.eq(sample.valid & sample.ready)
        self.sync += [
            If(tail,
                If(enters,
                    tail.eq(0),
                    If(taken, waiting.eq(sample.data), have.eq(PACK_SAMPLE_LANES)).Else(have.eq(0)),
                ),
            ).Elif(enters,
                If(last,
                    have.eq(0),
                ).Else(
                    have.eq(have - 1), waiting.eq(rest), tail.eq(sample.last),
                ),
            ).Elif(taken,
                waiting.eq(sample.data), have.eq(PACK_SAMPLE_LANES),
            ),
        ]
