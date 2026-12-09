#
# test_check.py: TestCheck, every test payload checked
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
# The test stream's checker (REQ-DEV-007): every test payload that arrives on
# slot 0 is checked against the pattern for its number, and the numbers that
# are missing or out of order are counted. It never holds its rx.
#
# The pattern a word is compared with is made a clock ahead, with the word
# before, into a register, so that the pattern's arithmetic and the
# comparison are not one path (ARCH-062), as the test source makes its
# words a clock ahead.

from migen import Cat, If, Replicate, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net.frame import NET_ALL_LANES, NET_DATA_BITS, NET_WORD_SIZE
from bitqan.slots.layouts import SLOT_PLACE_BITS, slot_rx
from bitqan.slots.packets import NET_TEST_NUMBER_BITS
from bitqan.slots.pattern import PATTERN_BYTE_BITS, pattern



def byte_bits(be):
    """A word's bits of its valid bytes: eight ones for each bit of `be`,
    as an expression of 32 bits."""
    return Cat(*[Replicate(be[k], PATTERN_BYTE_BITS) for k in range(NET_WORD_SIZE)])


class TestCheck(LiteXModule):
    """The test payloads' checker.

    Streams:
      rx  sink, slot_rx: `ready` is the constant 1 (ARCH-008);
          `length` is not read.
    Signals:
      clear       in, a pulse: take the next number as it comes.
      payload     out, a pulse: a payload ended.
      lost        out, a pulse: numbers were skipped, `amount` of them.
      amount      out, 32 bits, with `lost`.
      misordered  out, a pulse: a number before the one expected.
      corrupt     out, a pulse: a wrong byte, or fewer than 4 bytes.
    All outputs are registers. Registers: none. Clock domain: sys.
    """

    def __init__(self):
        """Builds the checker."""
        self.rx = stream.Endpoint(slot_rx)
        self.clear = Signal()
        self.payload = Signal()
        self.lost = Signal()
        self.amount = Signal(NET_TEST_NUMBER_BITS)
        self.misordered = Signal()
        self.corrupt = Signal()

        # 1: every word of rx into registers first.
        valid = Signal()
        data = Signal(NET_DATA_BITS, reset_less=True)
        be = Signal(NET_WORD_SIZE, reset_less=True)
        last = Signal(reset_less=True)
        self.comb += self.rx.ready.eq(1)
        self.sync += [
            valid.eq(self.rx.valid),
            data.eq(self.rx.data),
            be.eq(self.rx.be),
            last.eq(self.rx.last),
        ]

        # 2, 3: the number from word 0, fewer than 4 bytes corrupt; every
        # further word's valid bytes against the pattern, which stands in
        # `expect`, made with the word before. Whether a word is word 0
        # is a register of its own, `first`, kept beside `place`, so that
        # no comparison of `place` stands in front of the number's
        # arithmetic below (ARCH-062).
        place = Signal(SLOT_PLACE_BITS)
        first = Signal(reset=1)
        number = Signal(NET_TEST_NUMBER_BITS, reset_less=True)
        expect = Signal(NET_DATA_BITS, reset_less=True)
        marred = Signal()
        wrong = Signal()
        self.comb += If(first,
            wrong.eq(be != NET_ALL_LANES),
        ).Else(
            wrong.eq(((data ^ expect) & byte_bits(be)) != 0),
        )
        the_number = Signal(NET_TEST_NUMBER_BITS)
        self.comb += If(first, the_number.eq(data)).Else(the_number.eq(number))
        self.sync += If(valid,
            If(first, number.eq(data)),
            expect.eq(pattern(the_number, place + 1)),
            first.eq(last),
            If(last,
                place.eq(0),
                marred.eq(0),
            ).Else(
                place.eq(place + 1),
                marred.eq(marred | wrong),
            ),
        )

        # 4: with the last word, exactly one outcome, after `payload`.
        synced = Signal()
        expected = Signal(NET_TEST_NUMBER_BITS)
        ahead = Signal(NET_TEST_NUMBER_BITS)
        ends = valid & last
        bad = marred | wrong
        self.comb += ahead.eq(the_number - expected)
        later = ~ahead[NET_TEST_NUMBER_BITS - 1]
        self.sync += [
            self.payload.eq(ends),
            self.corrupt.eq(ends & bad),
            self.lost.eq(ends & ~bad & synced & later & (ahead != 0)),
            self.amount.eq(ahead),
            self.misordered.eq(ends & ~bad & synced & ~later),
            If(self.clear,
                synced.eq(0),
            ).Elif(ends & ~bad & (~synced | later),
                synced.eq(1),
                expected.eq(the_number + 1),
            ),
        ]
