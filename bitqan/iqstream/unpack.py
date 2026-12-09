#
# unpack.py: the IQ stream's unpack, the ring's words as sets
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
# The IQ stream's unpack: the ring's words read as the packets they are, a set
# a word with the packet's facts, for crossing 29 and the player. The fields of
# a packet's first three words are read at the places the format `iq_ring`
# gives: the ring's words have no `last` for a Depacketizer to go by. The
# sample bytes pass through an accumulator, lane 0 first, three bytes a sample.
#
# The facts are registers of their own, the source's; they change only once the
# set before has been taken, so that they never change under a waiting set. The
# head of the next packet is taken in the clock its last set leaves, so that a
# packet costs 4 clocks without a set: its three words of head and time, and
# its first word of samples.

from functools import reduce
from operator import or_

from migen import Cat, If, Mux, Replicate, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.iqstream.format import IQ_RING
from bitqan.iqstream.layouts import (IQ_SAMPLE_BITS, IQ_SETS_BITS, IQ_WORD_BITS, header_field,
                                     ring_read, sample_bytes_expr, tx_set)
from bitqan.iqstream.packets import IQ_SAMPLE_SIZE, IQ_WORD_SHIFT, IQ_WORD_SIZE
from bitqan.net.frame import NET_LENGTH_BITS
from bitqan.rfic.layouts import RFIC_BOTH_CHANNELS, RFIC_CHANNELS

# The bytes the accumulator holds at most: five that wait, and a word.
UNPACK_HELD_MAX = 5
UNPACK_ACC_SIZE = UNPACK_HELD_MAX + IQ_WORD_SIZE
UNPACK_BYTE_BITS = 8

# Vivado's attribute that keeps a net as it is written: a value made from
# registers stays whole in front of the late choice that takes it.
UNPACK_KEEP = ("keep", "true")


class Unpack(LiteXModule):
    """Reads the ring's words as packets and gives a set a word with the
    packet's facts.

    Streams:  `sink` (ring_read, in): from the ring's read-ahead; a backward
              register stage, so `sink.ready` is a register; held while a
              set waits.
              `source` (tx_set, out): to crossing 29; the set, `begin`,
              `last` and `valid` from registers, the facts `time`, `sets`,
              `channels`, `at_once` from registers; may wait.
    Signals:  `clear` (in): from the flush; returns to a packet's head,
              empties the accumulator and the source, drops the sink's
              words while high.
    Registers: none of software's.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the unpack; it has no parameter."""
        self.sink = stream.Endpoint(ring_read)
        self.source = source = stream.Endpoint(tx_set)
        self.clear = Signal()

        # The full stage at the sink (IF-002): its words and their `valid` from
        # a register, so that crossing 29's held word, which gates its `valid`,
        # does not reach the accumulator through the choice of the placing
        # (ARCH-062); `sink.ready` from a register as before.
        self.stage = stream.Buffer(ring_read, pipe_valid=True, pipe_ready=True)
        self.comb += self.sink.connect(self.stage.sink)
        word = self.stage.source

        # The packet's facts are the source's; its sets still to give, its
        # words of samples still to take, the bytes that wait. A packet in
        # the ring passed the check with the slot's length, so its words
        # fit NET_LENGTH_BITS.
        for signal in source.param.flatten() + [source.i0, source.q0, source.i1, source.q1,
                                                 source.begin, source.last]:
            signal.reset_less = True
        left = Signal(IQ_SETS_BITS, reset_less=True)
        words = Signal(NET_LENGTH_BITS, reset_less=True)
        acc = Signal(UNPACK_ACC_SIZE * UNPACK_BYTE_BITS, reset_less=True)
        have = Signal(max=UNPACK_ACC_SIZE + 1)
        first = Signal(reset_less=True)

        # What the clock's choices ask of those registers, each a register
        # of its own, set with what it stands for, so that no comparison
        # of 16 bits and no decoding of `channels` lies in front of the
        # choices (ARCH-062): `both` is `channels` naming both channels,
        # `final` is `left` at 1 (the packet's last set), `more` is `words`
        # not at 0, `filled` is the sets' state with a set's bytes in
        # `acc`, `low_zero` is the time's lower word at 0.
        both = Signal(reset_less=True)
        final = Signal(reset_less=True)
        more = Signal(reset_less=True)
        filled = Signal()
        low_zero = Signal(reset_less=True)

        # The source's register is free when empty or its set is taken.
        free = Signal()
        self.comb += free.eq(~source.valid | source.ready)
        self.sync += If(source.ready, source.valid.eq(0))

        # The fields of the packet's head and time, at the places of the
        # format `iq_ring`.
        sets = header_field(word.data, IQ_RING, "sets")
        channels = header_field(word.data, IQ_RING, "channels")[:RFIC_CHANNELS]

        # The words of samples: 3 bytes a sample, taken into `sample_bytes` in
        # HEAD from the head's fields, then rounded up to a word into a
        # register of their own, so that `words` takes a register in TIME_HIGH,
        # two clocks or more after HEAD, and the product and the rounding are
        # paths apart (ARCH-062).
        sample_bytes = Signal(NET_LENGTH_BITS + IQ_WORD_SHIFT, reset_less=True)
        samples_words = Signal(NET_LENGTH_BITS, reset_less=True)
        self.sync += samples_words.eq((sample_bytes + IQ_WORD_SIZE - 1) >> IQ_WORD_SHIFT)

        self.fsm = fsm = FSM(reset_state="HEAD")
        fsm.act("HEAD",
            # 1. sets and channels, once the set before has left.
            word.ready.eq(free),
            If(word.valid & free,
                NextValue(source.sets, sets),
                NextValue(source.channels, channels),
                NextValue(sample_bytes, sample_bytes_expr(sets, channels)),
                NextValue(both, channels == RFIC_BOTH_CHANNELS),
                NextValue(left, sets),
                NextValue(final, sets == 1),
                NextValue(first, 1),
                NextState("TIME_LOW"),
            ),
        )
        fsm.act("TIME_LOW",
            # 2. The counter's lower word.
            word.ready.eq(1),
            If(word.valid,
                NextValue(source.time[:IQ_WORD_BITS], word.data),
                NextValue(low_zero, word.data == 0),
                NextState("TIME_HIGH"),
            ),
        )
        fsm.act("TIME_HIGH",
            # 3. The counter's upper word; `at_once` for a time of 0; the
            #    words of samples.
            word.ready.eq(1),
            If(word.valid,
                NextValue(source.time[IQ_WORD_BITS:], word.data),
                NextValue(words, samples_words),
                NextValue(more, samples_words != 0),
                NextValue(source.at_once, low_zero & (word.data == 0)),
                NextState("SETS"),
            ),
        )

        # 4. The sets: a set leaves when the accumulator has its bytes and
        #    the source is free; a word is taken while words are left and
        #    at most five bytes wait once this clock's set has left.
        #    `free` holds the crossing's `ready`, the latest input of the
        #    clock: whether a set leaves is that and two registers alone,
        #    and whether a word fits is made for both cases from registers,
        #    a set leaving (`rest`, the bytes that then wait) and none, and
        #    `leaves` chooses between them last (ARCH-062).
        size = Signal(max=2 * IQ_SAMPLE_SIZE + 1)
        leaves = Signal()
        rest = Signal(max=UNPACK_ACC_SIZE + 1, reset_less=True)
        wanted = Signal()
        takes_after = Signal(attr={UNPACK_KEEP})
        takes_with = Signal(attr={UNPACK_KEEP})
        takes = Signal()
        self.comb += [
            size.eq(Mux(both, 2 * IQ_SAMPLE_SIZE, IQ_SAMPLE_SIZE)),
            leaves.eq(filled & free & ~self.clear),
            wanted.eq(fsm.ongoing("SETS") & word.valid & more & ~self.clear),
            takes_after.eq(wanted & (rest <= UNPACK_HELD_MAX)),
            takes_with.eq(wanted & (have <= UNPACK_HELD_MAX)),
            takes.eq(Mux(leaves, takes_after, takes_with)),
        ]
        fsm.act("SETS",
            word.ready.eq(takes),
            If(leaves & final, NextState("HEAD")),
        )

        # The set into the source: the first sample's channel by `channels`,
        # the second sample RX2's; a channel not named is 0.
        sample_bits = IQ_SAMPLE_BITS
        one, two = acc[:sample_bits], acc[sample_bits:2 * sample_bits]
        second = Mux(both, two, one)
        self.sync += If(leaves,
            source.valid.eq(1),
            source.begin.eq(first),
            source.last.eq(final),
            Cat(source.i0, source.q0).eq(Mux(source.channels[0], one, 0)),
            Cat(source.i1, source.q1).eq(Mux(source.channels[1], second, 0)),
            first.eq(0),
            left.eq(left - 1),
            final.eq(left == 2),
        )

        # The bytes that wait and the words left: a word taken adds its
        # bytes, a set leaving takes its own, the last set leaves none.
        # `rest`, `have` less a set's bytes, and whether a set's bytes are
        # there are registers made for the next clock in each case from
        # registers and chosen as `have` is, so that neither a placing nor
        # `leaves` waits for a subtraction or a comparison of `have`
        # (ARCH-062). Outside the sets `acc` is empty: no set's bytes are
        # there, and `rest` is a set's bytes short of 0, set once `both` is.
        # Each next value is made twice from registers alone, for a set
        # leaving (`_after`) and for none (`_with`), each with its own case
        # of a word taken; `leaves` chooses last. The two are kept apart
        # (UNPACK_KEEP).
        fsm.act("TIME_HIGH", NextValue(rest, -size))
        have_after, have_with = (Signal.like(have, attr={UNPACK_KEEP}) for _ in range(2))
        rest_after, rest_with = (Signal.like(rest, attr={UNPACK_KEEP}) for _ in range(2))
        filled_after, filled_with = (Signal(attr={UNPACK_KEEP}) for _ in range(2))
        self.comb += [
            have_after.eq(Mux(takes_after, rest + IQ_WORD_SIZE, Mux(final, 0, rest))),
            have_with.eq(Mux(takes_with, have + IQ_WORD_SIZE, have)),
            rest_after.eq(Mux(takes_after, rest + IQ_WORD_SIZE - size, Mux(final, 0, rest) - size)),
            rest_with.eq(Mux(takes_with, have + IQ_WORD_SIZE - size, rest)),
            filled_after.eq(~final & Mux(takes_after, rest + IQ_WORD_SIZE >= size, rest >= size)),
            filled_with.eq(Mux(takes_with, have + IQ_WORD_SIZE >= size, have >= size)),
        ]
        self.sync += [
            have.eq(Mux(leaves, have_after, have_with)),
            rest.eq(Mux(leaves, rest_after, rest_with)),
            If(takes,
                words.eq(words - 1),
                more.eq(words != 1),
            ),
            filled.eq(fsm.ongoing("SETS") & ~self.clear & Mux(leaves, filled_after, filled_with)),
        ]

        # The accumulator: a set's bytes out at the bottom, a word's in
        # above the bytes that wait, in place of what lay there (the
        # filling of a packet's last word, or anything after a clear).
        # Only the bytes below `have` count, so the word is placed above them
        # whether it is taken or not, and the bytes above say nothing until a
        # word taken writes them: `takes`, deep behind the crossing's `ready`,
        # chooses nothing here, and of the two next values, a word placed after
        # a set leaves and one placed with none leaving, `leaves` chooses last
        # (ARCH-062). With more bytes waiting than a word finds room above, the
        # bytes stay as they are; it changes only with a word offered or a set
        # leaving. With no byte waiting the word is placed alone: a slice of no
        # bits has no form in Verilog.
        # Each placing is an OR of its options, each masked by its count, and
        # `leaves` masks the two: a sum of products, kept as it is written
        # (UNPACK_KEEP, ARCH-062).
        shifted = Signal(len(acc))
        self.comb += shifted.eq(Mux(both,
                                    acc >> (2 * IQ_SAMPLE_SIZE * UNPACK_BYTE_BITS),
                                    acc >> (IQ_SAMPLE_SIZE * UNPACK_BYTE_BITS)))
        placed_after = Signal(len(acc), attr={UNPACK_KEEP})
        placed_with = Signal(len(acc), attr={UNPACK_KEEP})
        for placed, below, count in ((placed_after, shifted, rest), (placed_with, acc, have)):
            options = [Replicate(count == k, len(acc)) &
                       ((below[:UNPACK_BYTE_BITS * k] if k else 0) |
                        (word.data << (UNPACK_BYTE_BITS * k)))
                       for k in range(UNPACK_HELD_MAX + 1)]
            options.append(Replicate(count > UNPACK_HELD_MAX, len(acc)) & below)
            self.comb += placed.eq(reduce(or_, options))
        self.sync += If(leaves | word.valid,
                        acc.eq(Replicate(leaves, len(acc)) & placed_after |
                               Replicate(~leaves, len(acc)) & placed_with))

        # `clear`: back to the head, the accumulator and the source empty,
        # the sink's words dropped.
        for state in ("HEAD", "TIME_LOW", "TIME_HIGH", "SETS"):
            fsm.act(state, If(self.clear, word.ready.eq(1), NextState("HEAD")))
        self.sync += If(self.clear,
            have.eq(0),
            source.valid.eq(0),
        )
