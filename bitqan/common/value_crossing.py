#
# value_crossing.py: ValueCrossing, a value of several bits into another
#   clock domain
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
# The library's ValueCrossing: a value of several bits into another clock
# domain on a four-phase handshake of levels of our own (ARCH-031), with its
# row of the crossings' list (CDC-003) and the output `valid`, which tells
# whether the word at `o` was surely taken after the destination domain's reset
# began (ARCH-079).
#
# The source holds the word and raises a request; the destination takes
# the word and raises an acknowledge; the source drops the request; the
# destination drops the acknowledge; the source takes the next word. The
# request, its three registers in the destination, the acknowledge and its
# two stages in the source are a ring of seven registers, the request
# taking the inverse of the last. None has a reset and nothing else writes
# them, so the ring keeps its one change of level, and one word is on its
# way, whatever either clock does: a reset, a clock that stands, a first
# stage that resolves late. Nothing is asked again; there is no time-out.

from migen import If, Module, Mux, Signal
from migen.genlib.cdc import MultiReg

from bitqan.common.crossing_list import CROSSING_VALUE_MARK, CrossingRow

# The handshake's figures: `o` changes on the VALUE_CROSSING_LATENCY-th edge of
# the receiving clock after the edge of the sending one that took `i`, and a
# round is VALUE_CROSSING_ROUND_RECEIVER periods of the receiving clock (at
# least, at most) and VALUE_CROSSING_ROUND_SENDER of the sending one.
VALUE_CROSSING_LATENCY = 4
VALUE_CROSSING_ROUND_RECEIVER = (6, 8)
VALUE_CROSSING_ROUND_SENDER = (4, 6)

# A new value of `i` is at `o` within the longest round and the latency:
# VALUE_CROSSING_RECEIVER_PERIODS periods of the receiving clock and
# VALUE_CROSSING_SENDER_PERIODS of the sending one. A synchroniser's first
# stage that resolves late adds at most one period of its own clock:
# VALUE_CROSSING_LATE_PERIODS of the receiving clock on the request's way
# and as many of the sending one on the acknowledge's. A figure derived
# from the round or the latency counts them once for each value crossing
# it passes.
VALUE_CROSSING_RECEIVER_PERIODS = VALUE_CROSSING_ROUND_RECEIVER[1] + VALUE_CROSSING_LATENCY
VALUE_CROSSING_SENDER_PERIODS = VALUE_CROSSING_ROUND_SENDER[1]
VALUE_CROSSING_LATE_PERIODS = 1


class ValueCrossing(Module):
    """A value of several bits into another domain, every bit of each word
    at `o` from the same source clock. It delivers the newest value, not
    each one.

    Parameters:
        width:   the value's bits, 2 or more.
        cd_from: the domain of `i`.
        cd_to:   the domain of `o`.

    Signals:
        i (width, in, cd_from): the value.
        o (width, out, cd_to): the newest word that crossed; 0 while
                 `valid` is low.
        valid (1, out, cd_to): low from the destination domain's reset
                 until the second take counted after it, a take counting
                 only in a clock out of reset; that take's word was taken
                 after the first take, so after the reset began.
        taken (1, out, cd_from): high in the clock in which `i` is taken
                 into the holding register: the word of the next take.

    No stream, no register. Clock domains: cd_from (the holding register,
    the request and the acknowledge's stages) and cd_to (the request's
    stages, the acknowledge, the word's stages, `o` and `valid`).
    `crossing` is its row of the list; `mark` gives its registers their
    place, which its bus skew is bound by.
    """

    def __init__(self, width, cd_from, cd_to):
        """Builds the crossing; the parameters are the class's."""
        # A single bit crosses on BitCrossing.
        if width < 2:
            raise ValueError("a value crosses with 2 bits or more")
        self.crossing = CrossingRow("value", cd_from, cd_to, width)
        self.i = Signal(width)
        self.o = Signal(width)
        self.valid = Signal()
        self.taken = Signal()
        sync_from = getattr(self.sync, cd_from)
        sync_to = getattr(self.sync, cd_to)

        # The ring of levels (ARCH-031): no register of it has a reset, so
        # that neither domain's reset nor a stop of its clock adds or
        # removes a word on its way. The synchronisers' stages have none
        # either (Migen's MultiReg).
        request = Signal(reset_less=True)
        request_late = Signal(reset_less=True)
        acknowledge = Signal(reset_less=True)
        request_seen = Signal()
        acknowledge_seen = Signal()
        self._request_stages = MultiReg(request, request_seen, cd_to)
        self.specials += [
            self._request_stages,
            MultiReg(acknowledge, acknowledge_seen, cd_from),
        ]
        self._request = request
        # Kept as flip-flops of their own, so that the registers that
        # mark() names for the bus skew stay (ARCH-031).
        request.attr.add("no_retiming")

        # In cd_from: with the request down and the acknowledge seen down,
        # the holding register takes `i` (`taken`) and the request rises;
        # the request is the inverse of the acknowledge as seen, a clock
        # later. The holding register changes in no other clock, so it
        # stands still from the request's rise until the acknowledge has
        # risen and fallen again.
        held = Signal(width, reset_less=True)
        held.attr.add("no_retiming")
        self._held = held
        self.comb += self.taken.eq(~request & ~acknowledge_seen)
        sync_from += [
            request.eq(~acknowledge_seen),
            If(self.taken, held.eq(self.i)),
        ]

        # In cd_to: the request as seen is one register behind its two
        # stages, so that the word, on two stages of its own, has a clock
        # more to settle: a bit that reaches its first stage an edge after
        # the request is in the word taken. A take is the request as seen
        # high with the acknowledge still low; the acknowledge follows the
        # request as seen a clock later.
        word = Signal(width)
        self._word_stages = MultiReg(held, word, cd_to)
        self.specials += self._word_stages
        take = Signal()
        self.comb += take.eq(request_late & ~acknowledge)
        sync_to += [
            request_late.eq(request_seen),
            acknowledge.eq(request_late),
        ]

        # The word taken, and `valid` (ARCH-079): the first take out of
        # reset is marked, the second raises `valid` on the edge on which
        # its word reaches the output register. A take in a clock in reset
        # marks nothing, as the domain's reset overrides both.
        taken_word = Signal(width, reset_less=True)
        first_counted = Signal()
        sync_to += If(take,
            taken_word.eq(word),
            first_counted.eq(1),
            If(first_counted, self.valid.eq(1)),
        )

        # The word, or 0 until it is valid.
        self.comb += self.o.eq(Mux(self.valid, taken_word, 0))

    def mark(self, place):
        """Marks the holding register, the request and their first stages
        with the crossing's place, the registers its own bus skew is bound
        over (crossing_list's bound_commands). The acknowledge is one bit and needs no
        bound.

        place: the crossing's place in the design, as its row has it.
        """
        mark = (CROSSING_VALUE_MARK, place)
        self._held.attr.add(mark)
        self._request.attr.add(mark)
        for stages in (self._word_stages, self._request_stages):
            stages.first_stage_attr = {mark}
