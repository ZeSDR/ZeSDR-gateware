#
# payload_queue.py: PayloadQueue, a slot's payload made whole, counted, summed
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
# The library's PayloadQueue: what stands between a user of a UDP slot that
# makes its payload word by word and the slot, which takes whole payloads only
# (ARCH-018). A lean FrameQueue with a byte count and a one's-complement sum in
# front of it, written once for every user: the payload's length and the sum
# the UDP checksum takes of it are its facts, valid with every word from the
# first (IF-003, ARCH-014). Its sink never waits, so a user whose words stop
# holds nobody; what it cannot keep it forgets and counts (IF-004, LOSS-001).
# The sink's word goes into a register first, so that the count, the sum and
# the memory are between registers and no user's logic in front of the queue
# adds to their depth (IF-002). The sum is kept as a plain sum of the 16-bit
# halves, folded only once it stands in a register: a second stage holds the
# word while its count and its sum are taken, so that the halves' addition and
# the fold are not one path (ARCH-062). Its fold() is the library's one fold of
# a one's-complement sum, which the shared path's checksum unit takes as well,
# ones_add() the one addition of two 16-bit numbers in one's complement, the
# slots' wrap's, and plain_sum() the one addition of a word's halves, which the
# test stream's source takes (COMP-001).

from migen import Cat, If, Mux, Replicate, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_queue import FrameQueue

# The payload's word: 32 bits of data, a bit of `be` a byte.
PAYLOAD_DATA_BITS = 32
PAYLOAD_LANES = PAYLOAD_DATA_BITS // 8

# The facts: the payload's bytes, and its one's-complement sum of 16 bits.
PAYLOAD_LENGTH_BITS = 16
PAYLOAD_SUM_BITS = 16

# A plain sum of a payload's 16-bit halves: 2^15 halves of the longest
# payload, each below 2^16, stay below 2^31, so 32 bits never wrap, and
# fold() takes 32 bits.
PAYLOAD_PLAIN_SUM_BITS = 32

# The layouts of the queue's two ends, and of the frame queue inside.
PAYLOAD_SINK = stream.EndpointDescription(
    [("data", PAYLOAD_DATA_BITS), ("be", PAYLOAD_LANES), ("error", 1)])
PAYLOAD_SOURCE = stream.EndpointDescription(
    [("data", PAYLOAD_DATA_BITS), ("be", PAYLOAD_LANES)],
    [("length", PAYLOAD_LENGTH_BITS), ("sum", PAYLOAD_SUM_BITS)])
PAYLOAD_STORED = stream.EndpointDescription(
    PAYLOAD_SINK.payload_layout, PAYLOAD_SOURCE.param_layout)


def fold(total):
    """A one's-complement sum of 16 bits from a plain sum: its carries
    added back in, twice (the second time they can no longer carry).

    total: a Migen value of at most 32 bits.
    Returns an expression of 16 bits."""
    once = total[:PAYLOAD_SUM_BITS] + total[PAYLOAD_SUM_BITS:]
    return (once[:PAYLOAD_SUM_BITS] + once[PAYLOAD_SUM_BITS])[:PAYLOAD_SUM_BITS]


def ones_add(a, b):
    """The one's-complement sum of two 16-bit numbers: their sum, and the
    same with one more, chosen by the first one's carry, so that the carry
    is added back in without a second addition behind the first. Two such numbers sum to 2^17 - 2 at
    most, so the carry never carries again.

    a, b: Migen values of PAYLOAD_SUM_BITS bits.
    Returns an expression of PAYLOAD_SUM_BITS bits.
    """
    plain = a + b
    plus = a + b + 1
    return Mux(plain[PAYLOAD_SUM_BITS], plus[:PAYLOAD_SUM_BITS], plain[:PAYLOAD_SUM_BITS])


def plain_sum(total, word, be):
    """A word's two halves added to a running plain sum, which fold()
    makes the one's-complement sum: the halves in network order, the first
    byte the upper one, a byte whose `be` is low taken as 0. The carries
    are not brought round here, so that the addition and the fold are two
    paths, each between registers (ARCH-062).

    total: the running plain sum, a Migen value of at most
           PAYLOAD_PLAIN_SUM_BITS bits.
    word:  the word's `data`, 32 bits.
    be:    the word's `be`, 4 bits.
    Returns an expression; its assignment to a sum of
    PAYLOAD_PLAIN_SUM_BITS bits never wraps within a payload.
    """
    # The bytes, each 0 where it is not there; the two 16-bit halves.
    lanes = [word[8 * k:8 * k + 8] & Replicate(be[k], 8) for k in range(PAYLOAD_LANES)]
    halves = [Cat(lanes[2 * h + 1], lanes[2 * h]) for h in range(PAYLOAD_LANES // 2)]
    return total + halves[0] + halves[1]


class PayloadQueue(LiteXModule):
    """A payload taken as it is made and offered whole, with its length
    and its sum from the first word; forgotten if it ends with `error`, is
    empty, or a word of it found the memory full.

    Streams:  `sink`, of PAYLOAD_SINK: the payload as it arrives; `ready`
              always high; the source may pause between words; `error`
              with the last word forgets the payload. Into a forward
              register stage, which nothing reads in front of.
              `source`, of PAYLOAD_SOURCE: the payload whole, without a
              gap, `length` (bytes) and `sum` (the one's-complement sum of
              its 16-bit words in network order, an odd last byte padded
              with 0) valid with every word. Registered.
    Signals:  `kept` and `dropped` (out): registers, each high for the
              one clock after a payload's last word left the second
              register stage for the memory, by whether the payload stays:
              the user's two counts.
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).

    depth:  the words of payload, of any number: at least the longest
            payload, and what the user needs to bridge the wire's pauses.
    frames: the payloads that may wait whole.
    """

    def __init__(self, depth, frames):
        """Builds the queue; the arguments are the class's."""
        self.sink = stream.Endpoint(PAYLOAD_SINK)
        self.source = stream.Endpoint(PAYLOAD_SOURCE)
        self.kept = Signal()
        self.dropped = Signal()

        # IF-002: the sink's word into a forward register stage; the
        # queue behind it never waits, so neither does the sink. A second
        # stage holds the word while its count and its sum are taken.
        self.stage = stage = stream.Buffer(PAYLOAD_SINK)
        self.held = held = stream.Buffer(PAYLOAD_SINK)
        word = stage.source
        self.comb += [
            self.sink.connect(stage.sink),
            word.connect(held.sink),
        ]

        # The lean frame queue that holds the payloads (ARCH-071).
        self.queue = FrameQueue(PAYLOAD_STORED, depth, frames)

        # The count and the plain sum of the payload up to the word in the
        # second stage, that word included, and whether that count is 0, a
        # register beside it, so that the queue's decision to keep reads no
        # compare of the count (ARCH-062): a word that follows a last one
        # begins a payload. RST-001: the three are datapath; `begins` is
        # control.
        count = Signal(PAYLOAD_LENGTH_BITS, reset_less=True)
        empty = Signal(reset_less=True)
        total = Signal(PAYLOAD_PLAIN_SUM_BITS, reset_less=True)
        begins = Signal(reset=1)
        self.sync += If(word.valid & word.ready,
            count.eq(Mux(begins, 0, count) + stream.byte_count(word.be)),
            empty.eq((begins | empty) & (word.be == 0)),
            total.eq(plain_sum(Mux(begins, 0, total), word.data, word.be)),
            begins.eq(word.last),
        )

        # The payload into the queue, its facts with its last word: the
        # count as it stands, the sum folded from its register (ARCH-062).
        # An empty payload is forgotten, one with `error` too (FrameQueue).
        out = held.source
        self.comb += [
            out.connect(self.queue.sink),
            self.queue.sink.length.eq(count),
            self.queue.sink.sum.eq(fold(total)),
            self.queue.discard.eq(out.last & empty),
        ]

        # The two counts' events, from registers (IF-002): the decision
        # to keep is the depth of the count, the queue's room and its
        # records', which a user's logic behind it must not add to.
        self.sync += [
            self.dropped.eq(self.queue.dropped),
            self.kept.eq(out.valid & out.last & ~self.queue.dropped),
        ]

        # The payloads out, whole.
        self.comb += self.queue.source.connect(self.source, omit={"error"})
