#
# burst_arbiter.py: BurstArbiter, frames of several sources by shares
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
# The library's BurstArbiter: whole frames of several sources onto one
# stream, each source a burst of frames in a row while others wait
# (REQ-NET-004). Upstream's packet.Arbiter has one policy, a frame each. The
# wire's arbiter waits `linger` clocks behind a frame for the next of the same
# burst (ARCH-075); with a burst of 0 for the on-board lane and `linger` 0 it
# is the slots' join that prefers the wire (ARCH-082).
#
# The grant is decided at a frame's last word, and while the holder offers
# nothing. The next source is the first, in
# rising order from the holder's next around to the holder itself, that
# offers and whose burst is not 0; failing that, the first that offers.
# The holder offers in the clock of its last word, so it is the last
# candidate of a burst that is not 0: a source with a burst of 0 gets the
# grant at a last word only from a holder whose burst is 0 as well.

from functools import reduce
from operator import or_

from migen import Case, If, Signal, bits_for
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

# The sources: two, as every user of the arbiter has (MOD-001).
BURST_SOURCES = 2

# The count of frames in a row, which stops at its largest value.
BURST_COUNT_BITS = 8
BURST_COUNT_MAX = 2**BURST_COUNT_BITS - 1


class BurstArbiter(LiteXModule):
    """Frames of two sources onto one stream, one whole frame at a time,
    each source a set number of frames in a row while others wait.

    Streams:  `sinks[0]` and `sinks[1]`, of `layout`: whole frames.
              `source`, of `layout`: one frame at a time; the granted sink
              is connected to it, without a register.
    Signals:  `bursts[0]` and `bursts[1]` (in, `burst_bits`): frames in a row
              while another source waits; 0: only while all others are
              idle. Registers' outputs.
              `grant` (out): the source that holds the stream.
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).

    layout:     the streams' layout.
    burst_bits: the width of each burst setting, at most BURST_COUNT_BITS.
    linger:     the clocks the grant waits, behind a frame's last word, for
                the next frame of the same source.
    """

    def __init__(self, layout, burst_bits, linger):
        """Builds the arbiter; the arguments are the class's. Raises
        ValueError for a burst wider than the count, or a negative
        linger."""
        if not 0 < burst_bits <= BURST_COUNT_BITS or linger < 0:
            raise ValueError(f"BurstArbiter: burst_bits {burst_bits}, linger {linger}")
        n = BURST_SOURCES
        self.sinks = [stream.Endpoint(layout) for _ in range(n)]
        self.bursts = [Signal(burst_bits) for _ in range(n)]
        self.source = stream.Endpoint(layout)
        self.grant = Signal(max=n)

        # The granted sink is connected to the source.
        self.comb += Case(self.grant, {
            number: sink.connect(self.source) for number, sink in enumerate(self.sinks)})

        # The state: frames in a row of the holder's turn, the frame under
        # way or the next included, so that whether the burst is reached
        # is a compare of a register with the burst, no adder in front of
        # it (ARCH-062); the clocks still to wait behind its last frame,
        # and whether that wait is over, a register beside it; a frame
        # under way.
        count = Signal(BURST_COUNT_BITS, reset=1)
        wait = Signal(bits_for(linger))
        waited = Signal(reset=1)
        in_frame = Signal()
        source = self.source
        taken = Signal()
        at_last = Signal()
        self.comb += [
            taken.eq(source.valid & source.ready),
            at_last.eq(taken & source.last),
        ]

        # The holder's facts: whether it offers, whether its count, this
        # frame included, has reached its burst, whether another offers.
        holder_offers = Signal()
        reached = Signal()
        other_offers = Signal()
        self.comb += Case(self.grant, {number: [
            holder_offers.eq(self.sinks[number].valid),
            reached.eq(count >= self.bursts[number]),
            other_offers.eq(reduce(or_, [sink.valid for other, sink in enumerate(self.sinks)
                                         if other != number])),
        ] for number in range(n)})

        # The next source, by the order above.
        pick = Signal(max=n)
        self.comb += Case(self.grant, {
            number: self._choose(pick, number) for number in range(n)})

        # The grant moves at a last word when the holder's burst is sent and
        # another source offers, or while the holder offers nothing outside
        # a frame, its wait over, and another offers.
        move = Signal()
        self.comb += move.eq(
            (at_last & other_offers & reached & (pick != self.grant)) |
            (~holder_offers & ~in_frame & waited & other_offers))
        self.sync += [
            If(taken, in_frame.eq(~source.last)),
            If(move,
                self.grant.eq(pick),
                count.eq(1),
                wait.eq(0),
                waited.eq(1),
            ).Elif(at_last,
                If(count != BURST_COUNT_MAX, count.eq(count + 1)),
                wait.eq(linger),
                waited.eq(linger == 0),
            ).Elif(~waited,
                wait.eq(wait - 1),
                waited.eq(wait == 1),
            ),
        ]

    def _choose(self, pick, holder):
        """The statements that set `pick` to the next source after
        `holder`: the first, from the holder's next around to the holder,
        that offers with a burst that is not 0; failing that, the first
        that offers; failing both, the holder.

        pick:   the signal set.
        holder: the number of the source that holds the grant.
        Returns one statement, a chain of If and Elif.
        """
        n = len(self.sinks)
        order = [(holder + step) % n for step in range(1, n + 1)]
        choices = ([(self.sinks[k].valid & (self.bursts[k] != 0), k) for k in order] +
                   [(self.sinks[k].valid, k) for k in order])
        chain = If(choices[0][0], pick.eq(choices[0][1]))
        for condition, number in choices[1:]:
            chain = chain.Elif(condition, pick.eq(number))
        return chain.Else(pick.eq(holder))

