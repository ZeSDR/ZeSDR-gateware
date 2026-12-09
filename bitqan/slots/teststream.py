#
# teststream.py: TestStream, the register block net_test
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
# The test stream (REQ-DEV-007): the register block net_test, its five counts,
# and its two halves on slot 0's interface. length, period and count are a set
# committed by net_test_apply (REG-003, ARCH-056) through a SettingLatch; their
# reset values are in force from reset. `run` stands by itself. The counts are
# EventCounters: they are fewer than eight and of another register block than
# the slots' bank (ARCH-074).
#
# The clocks of a commit: the bus writes net_test_apply in clock A; the
# RawCSR's strobe is high in A + 1; registered once more it is the latch's
# commit in A + 2 (REG-002); the set is in force from A + 3.

from migen import Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRStatus, CSRStorage

from bitqan.common.event_counter import EventCounter
from bitqan.common.raw_csr import RawCSR
from bitqan.common.setting_latch import SettingLatch
from bitqan.net.frame import NET_LENGTH_BITS
from bitqan.slots.layouts import SLOT_TEST_SETTING_BITS, slot_status
from bitqan.slots.packets import NET_TEST_NUMBER_BITS
from bitqan.slots.test_check import TestCheck
from bitqan.slots.test_source import TestSource

# The settings: name, width, reset value.
TEST_SETTINGS = (("length", NET_LENGTH_BITS, 64), ("period", SLOT_TEST_SETTING_BITS, 0),
                 ("count", SLOT_TEST_SETTING_BITS, 0))

# The registers' words in the block.
TEST_WORDS = dict(length=0, period=1, count=2, run=3, sent=4, rx_payloads=5, rx_lost=6,
                  rx_misordered=7, rx_corrupt=8, rx_clear=9, apply=10)

# The counts that count one an event: their order in their EventCounter.
TEST_COUNTS = ("sent", "rx_payloads", "rx_misordered", "rx_corrupt")


class TestStream(LiteXModule):
    """The register block net_test and the test stream's two halves.

    Registers (prefixed by the block's name net_test):
      length, period, count  CSRStorage, committed by apply.
      run          CSRStorage: 1 makes payloads; rising, the numbers and
                   `sent` start at 0.
      sent, rx_payloads, rx_lost, rx_misordered, rx_corrupt
                   CSRStatus: the counts.
      rx_clear     RawCSR strobe: a write of 1 clears the four rx counts
                   and the expected number.
      apply        RawCSR strobe: a write of bit 0 commits length, period
                   and count.
    Streams:
      tx     source, slot_tx: the source's, to the Wrap's tx[2].
      rx     sink, slot_rx: the checker's, from the Unwrap's rx[2]; never
             held.
      event  source, slots_event_sum: the bank's input `test`.
    Records:
      status  in, slot_status: slot 0's; `set` is read.
    Clock domain: sys.
    """

    def __init__(self):
        """Builds the block."""
        self.status = Record(slot_status)

        # The registers, each at its word.
        descriptions = {
            "length": "Bytes a payload; under 4 counts as 4.",
            "period": "Clocks of sys from one payload's start to the next.",
            "count": "Payloads to make; 0: until run is cleared.",
        }
        for name, width, reset in TEST_SETTINGS:
            setattr(self, name, CSRStorage(width, reset=reset, n=TEST_WORDS[name], name=name,
                                           description=descriptions[name]))
        self.run = CSRStorage(1, n=TEST_WORDS["run"], name="run",
                              description="1: make payloads; rising: the numbers start at 0.")
        statuses = {
            "sent": "Payloads made since run rose: sent, refused or dropped.",
            "rx_payloads": "Payloads received.",
            "rx_lost": "Numbers skipped.",
            "rx_misordered": "Payloads with a number before the one expected.",
            "rx_corrupt": "Payloads with a wrong byte, or under 4 bytes.",
        }
        for name, text in statuses.items():
            setattr(self, name, CSRStatus(32, n=TEST_WORDS[name], name=name, description=text))
        self.rx_clear = RawCSR(1, "rx_clear", "A write of 1 clears the four rx counts and the "
                               "expected number.", "strobe", n=TEST_WORDS["rx_clear"])
        self.apply = RawCSR(1, "apply", "A write of bit 0 commits length, period and count "
                            "together.", "strobe", n=TEST_WORDS["apply"])

        # The committed set; its commit and the clear registered once
        # (REG-002).
        self.latch = SettingLatch(TEST_SETTINGS, "sys", "sys", with_apply=False)
        commit = Signal()
        clear = Signal()
        self.sync += [commit.eq(self.apply.strobe), clear.eq(self.rx_clear.strobe)]
        self.comb += [getattr(self.latch.i, name).eq(getattr(self, name).storage)
                      for name, _, _ in TEST_SETTINGS]
        self.comb += self.latch.commit.eq(commit)

        # The two halves.
        self.source = TestSource()
        self.check = TestCheck()
        self.tx = self.source.tx
        self.rx = self.check.rx
        self.event = self.source.event
        self.comb += [
            self.source.set.eq(self.status.set),
            self.source.run.eq(self.run.storage),
            self.source.length.eq(self.latch.o.length),
            self.source.period.eq(self.latch.o.period),
            self.source.count.eq(self.latch.o.count),
            self.check.clear.eq(clear),
        ]

        # The counts: `sent` cleared by run's rise, the four by rx_clear.
        self.counts = EventCounter(events=len(TEST_COUNTS))
        self.lost = EventCounter(amount_bits=NET_TEST_NUMBER_BITS)
        events = dict(sent=self.source.made, rx_payloads=self.check.payload,
                      rx_misordered=self.check.misordered, rx_corrupt=self.check.corrupt)
        for k, name in enumerate(TEST_COUNTS):
            self.comb += [
                self.counts.event[k].eq(events[name]),
                self.counts.clear[k].eq(self.source.restart if name == "sent" else clear),
                getattr(self, name).status.eq(self.counts.count[k]),
            ]
        self.comb += [
            self.lost.event.eq(self.check.lost),
            self.lost.amount[0].eq(self.check.amount),
            self.lost.clear.eq(clear),
            self.rx_lost.status.eq(self.lost.count[0]),
        ]
