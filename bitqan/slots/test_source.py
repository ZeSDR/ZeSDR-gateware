#
# test_source.py: TestSource, numbered test payloads at a set pace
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
# The test stream's source (REQ-DEV-007): it makes numbered test payloads at a
# set pace and is never held by the path. A payload made is first owed, as a
# ticket with its number, in a queue of 16; it is generated when the slot can
# take it. One made while 16 are owed is dropped and counted in slot 0's
# tx_dropped (ARCH-018). The slot wants a payload's sum with its first word, so
# a payload is generated twice: the prepare run adds its words up, the send run
# offers them; the prepare run of a payload overlaps the send run of the one
# before.
#
# The words are the pattern of pattern.py; the sum is the library's plain
# sum of the PayloadQueue, a word a clock, written once, and folded by the
# library's fold() as the send run takes it, so that the addition and the
# fold are two paths (ARCH-062).

from migen import If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_gate import FrameGate
from bitqan.common.frame_queue import last_be
from bitqan.common.payload_queue import PAYLOAD_PLAIN_SUM_BITS, fold, plain_sum
from bitqan.common.queue import Queue
from bitqan.net.frame import NET_LANE_BITS, NET_LENGTH_BITS, NET_WORD_SIZE
from bitqan.slots.layouts import (SLOT_PLACE_BITS, SLOT_TEST_SETTING_BITS, SLOT_TX_DROPPED,
                                  slot_tx, slots_ticket)
from bitqan.slots.loss_report import LossReport
from bitqan.slots.packets import NET_TEST_HEADER_SIZE, NET_TEST_NUMBER_BITS
from bitqan.slots.pattern import pattern
from bitqan.slots.roles import SLOT_TEST

# The payloads that may be owed at once; a payload beyond them is dropped
# and counted (ARCH-018).
TEST_OWED = 16



class TestSource(LiteXModule):
    """Numbered test payloads at a set pace, never held.

    Streams:
      tx     source, slot_tx, whole: from registers; `valid` stays high
             from a payload's first word to its last.
      event  source, slots_event_sum: the bank's input `test`, the payloads
             that found no room since the last event (LossReport).
             Registers.
    Signals (in, registers' outputs):
      set     the slot is set (its status).
      run     1: make payloads.
      length  committed: bytes a payload; under 4 counts as 4.
      period  committed: clocks from one payload's start to the next.
      count   committed: payloads to make; 0: without end.
    Signals (out, pulses):
      made     a payload was made, whether it found room or not.
      restart  `run` rose.
    Registers: none. Clock domain: sys.
    """

    def __init__(self):
        """Builds the source."""
        self.tx = stream.Endpoint(slot_tx)
        self.set = Signal()
        self.run = Signal()
        self.length = Signal(NET_LENGTH_BITS)
        self.period = Signal(SLOT_TEST_SETTING_BITS)
        self.count = Signal(SLOT_TEST_SETTING_BITS)
        self.made = Signal()
        self.restart = Signal()

        # The payload's length as it is made, 4 at least, and its words W:
        # a register, derived once from the committed `length` a clock
        # after it, so that the clamp, the rounding and the pacer's compare
        # are not one path (REG-001, ARCH-062).
        length = Signal(NET_LENGTH_BITS)
        words = Signal(NET_LENGTH_BITS, reset_less=True)
        self.comb += length.eq(Mux(self.length < NET_TEST_HEADER_SIZE, NET_TEST_HEADER_SIZE,
                                   self.length))
        self.sync += words.eq((length + NET_WORD_SIZE - 1)[NET_LANE_BITS:])

        # The pacer, the tickets owed, the two runs, the dropped count.
        ticket = self._pacer(words)
        self.room = FrameGate(slots_ticket)
        self.owed = Queue(slots_ticket, TEST_OWED, "lut")
        self.comb += [
            ticket.connect(self.room.sink),
            self.room.source.connect(self.owed.sink),
        ]

        # The tickets owed, the queue's `level`, its stage's among them:
        # 16 are owed and no more.
        self.comb += self.room.allow.eq(self.owed.level < TEST_OWED)
        prepared = self._prepare(length)
        self._send(prepared)

        # The tickets that found no room: slot 0's tx_dropped (ARCH-018).
        self.report = LossReport(SLOT_TEST, SLOT_TX_DROPPED)
        self.event = self.report.event
        self.comb += self.report.add.eq(self.room.dropped)

    def _pacer(self, words):
        """A ticket every `period` clocks, never sooner than W + 1 clocks
        after the one before, while `run` and `set` are high, `run` was
        high in the clock before, and more are to be made. Returns the
        ticket stream: one word, its number, for one clock."""
        ticket = stream.Endpoint(slots_ticket)
        run_before = Signal()
        made_count = Signal(NET_TEST_NUMBER_BITS)
        elapsed = Signal(SLOT_TEST_SETTING_BITS)
        started = Signal()
        due = Signal()

        # `restart` and the numbers from 0 when `run` rises.
        self.sync += run_before.eq(self.run)
        self.comb += self.restart.eq(self.run & ~run_before)

        # Due: the period and W + 1 clocks have passed, or none was made.
        # The period less one is a register, so that no adder stands in
        # front of the comparison (ARCH-062): it follows a commit a clock
        # later, and a period of 0 is due at once, as 1 is.
        before = Signal(SLOT_TEST_SETTING_BITS)
        self.sync += before.eq(Mux(self.period == 0, 0, self.period - 1))
        self.comb += due.eq(~started | ((elapsed >= before) & (elapsed >= words)))
        more = (self.count == 0) | (made_count < self.count)
        self.comb += self.made.eq(self.run & run_before & self.set & more & due)

        self.sync += [
            If(self.restart,
                made_count.eq(0),
                started.eq(0),
            ).Elif(self.made,
                made_count.eq(made_count + 1),
                started.eq(1),
                elapsed.eq(0),
            ).Elif(elapsed != 2**SLOT_TEST_SETTING_BITS - 1,
                elapsed.eq(elapsed + 1),
            ),
            ticket.valid.eq(self.made),
            ticket.number.eq(made_count),
        ]
        self.comb += ticket.last.eq(1)
        return ticket

    def _prepare(self, length):
        """The prepare run: takes a ticket and `length`, generates the
        payload's words a clock each and adds them up. Returns its
        registers: `valid` (prepared), `number`, `length`, `sum` (the
        plain sum, which the send run folds), and `take`, which the send
        run raises to take them."""
        out = dict(valid=Signal(), number=Signal(NET_TEST_NUMBER_BITS, reset_less=True),
                   length=Signal(NET_LENGTH_BITS, reset_less=True),
                   sum=Signal(PAYLOAD_PLAIN_SUM_BITS, reset_less=True), take=Signal())
        adding = Signal()
        place = Signal(SLOT_PLACE_BITS)
        last_place = Signal(SLOT_PLACE_BITS, reset_less=True)
        total = Signal(PAYLOAD_PLAIN_SUM_BITS, reset_less=True)
        source = self.owed.source

        # ARCH-062: the word to add stands in registers, made a clock
        # ahead from its place, so that the pattern and the sum are not one
        # path: `word` and `be` are the word at `place`, `last` that it is
        # the payload's last.
        word = Signal(len(self.tx.data), reset_less=True)
        be = Signal(len(self.tx.be), reset_less=True)
        last = Signal(reset_less=True)
        next_total = plain_sum(total, word, be)

        # The word after the one in the registers, its valid bytes, and
        # whether it is the last.
        next_place = place + 1
        next_last = next_place == last_place
        first_last = length <= NET_WORD_SIZE

        # Rest: take a ticket when nothing is prepared or it is taken now,
        # with the payload's first word, the number itself.
        free = ~adding & (~out["valid"] | out["take"])
        self.comb += source.ready.eq(free)
        self.sync += [
            If(out["take"], out["valid"].eq(0)),
            If(source.valid & free,
                adding.eq(1),
                place.eq(0),
                total.eq(0),
                out["number"].eq(source.number),
                out["length"].eq(length),
                last_place.eq((length - 1)[NET_LANE_BITS:]),
                word.eq(source.number),
                be.eq(last_be(length, first_last, NET_WORD_SIZE)),
                last.eq(first_last),
            # Adding: the word in the registers into the sum, the next one
            # into the registers.
            ).Elif(adding,
                total.eq(next_total),
                place.eq(next_place),
                word.eq(pattern(out["number"], next_place)),
                be.eq(last_be(out["length"], next_last, NET_WORD_SIZE)),
                last.eq(next_last),
                If(last,
                    adding.eq(0),
                    out["valid"].eq(1),
                    out["sum"].eq(next_total),
                ),
            ),
        ]
        return out

    def _send(self, prepared):
        """The send run: a prepared payload starts in the first clock in
        which the one before has left; its words are generated anew, each
        when the one before is taken, into registers that drive tx."""
        tx = self.tx
        number = Signal(NET_TEST_NUMBER_BITS, reset_less=True)
        place = Signal(SLOT_PLACE_BITS, reset_less=True)
        last_place = Signal(SLOT_PLACE_BITS, reset_less=True)
        taken = tx.valid & tx.ready
        free = ~tx.valid | (taken & tx.last)
        start = prepared["valid"] & free
        self.comb += prepared["take"].eq(start)

        # The first word from the prepared registers, each next one from
        # the payload's own.
        first_last = prepared["length"] <= NET_WORD_SIZE
        next_place = place + 1
        next_last = next_place == last_place
        self.sync += [
            If(start,
                tx.valid.eq(1),
                number.eq(prepared["number"]),
                place.eq(0),
                last_place.eq((prepared["length"] - 1)[NET_LANE_BITS:]),
                tx.length.eq(prepared["length"]),
                tx.sum.eq(fold(prepared["sum"])),
                tx.data.eq(prepared["number"]),
                tx.last.eq(first_last),
                tx.be.eq(last_be(prepared["length"], first_last, NET_WORD_SIZE)),
            ).Elif(taken & tx.last,
                tx.valid.eq(0),
            ).Elif(taken,
                place.eq(next_place),
                tx.data.eq(pattern(number, next_place)),
                tx.last.eq(next_last),
                tx.be.eq(last_be(tx.length, next_last, NET_WORD_SIZE)),
            ),
        ]

