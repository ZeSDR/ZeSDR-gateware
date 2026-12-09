#
# udp_slots.py: UdpSlots, the block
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
# The UDP slots, the block (REQ-NET-003 to -009, REQ-DEV-007): the seven
# modules of the block, joined, and what the block is given, handed out. It
# holds no logic, no register and no state of its
# own but three crossings and the hold in front of each: every module is in
# sys, and the set of the radio's three slots crosses into the port's clock
# here, at the record's owner, a cleared one held low long enough for the
# slowest port to take it (ARCH-030, ARCH-122; rows 43 to 45). The Test Stream
# is inside it (ARCH-018). It hands its two register blocks over as
# `register_blocks`, each its submodule and left out of its own collection
# (ARCH-080).
#
# A build may leave out the Test Stream and the users of slots 1, 2 and 3
# outside (ARCH-131): the slots learn it from `users`. The Test Stream left out
# is the library's Absent in its place, made against the modules it would be
# joined to; a radio slot whose user is left out has no hold and no crossing,
# its status_rfic the constant 0. Such a slot is built as every slot and stays
# off (SlotRegisters).

from types import SimpleNamespace

from migen import Record
from litex.gen import LiteXModule

from bitqan.common.absent import ABSENT_SINK, ABSENT_SOURCE, ABSENT_TAKES, Absent
from bitqan.common.bit_crossing import BitCrossing
from bitqan.slots.layouts import slot_status_rfic
from bitqan.slots.off_hold import OffHold
from bitqan.slots.receive_store import ReceiveStore
from bitqan.slots.registers import SlotRegisters
from bitqan.slots.roles import SLOT_DOWNMIX, SLOT_IQ, SLOT_SPECTRUM, SLOT_TEST
from bitqan.slots.teststream import TestStream
from bitqan.slots.unwrap import Unwrap
from bitqan.slots.wrap import Wrap

class UdpSlots(LiteXModule):
    """The UDP slots: a slot's frames into payloads and back.

    Streams:
      slots_rx     sink, net.frame, arriving, never waits: from the shared
                   path; the receive store's.
      local_rx     sink, net.frame, whole: a frame from Linux for a slot.
      slots_tx     source, net.frame, whole: to the shared path.
      linux_local  source, net.frame, whole: to Linux's MAC.
      slot         dict of slot to its interface for the users outside:
                   slot[1] has `tx` (sink, slot_tx), `rx` (source,
                   slot_rx) and `status` (slot_status); slot[2] and
                   slot[3] `tx` and `status`. Each has `status_rfic`
                   too, out, slot_status_rfic in cd_rfic: its status's
                   `set`, a cleared one held low by an OffHold,
                   crossed into the port's clock (ARCH-122).
    Records:
      identity  in, bitqan.net's identity; claims  out, bitqan.net's
      claims.
    Register blocks:
      register_blocks  {"slot": SlotRegisters, "net_test": TestStream},
                       without net_test in a build without the test
                       stream.
    Crossings: a BitCrossing, sys to cd_rfic, for each radio slot whose
    user is built, its `set` behind its OffHold (rows 43 to 45);
    `upstream_crossings` is empty.
    Clock domains: sys; cd_rfic for the crossed `set`s alone.
    """

    def __init__(self, cd_rfic, slowest_clock_sys, users):
        """Builds the block and joins its modules.

        cd_rfic: the port's clock domain's name, as the data port gives
                 it to the users of the samples.
        slowest_clock_sys: a clock of the slowest port in clocks of sys,
                 as the data port gives it, for the OffHolds.
        users:   the slots whose user the build has, by their roles'
                 numbers, as System takes them from the features built."""
        self.registers = SlotRegisters(users)
        self.store = ReceiveStore()
        self.unwrap = Unwrap()
        self.wrap = Wrap()
        events = self.registers.events
        status = self.registers.status

        # The Test Stream, or Absent in its place when it is left out,
        # made against the modules it is joined to (ARCH-131).
        self.test_stream = TestStream() if SLOT_TEST in users else Absent([
            ("rx", ABSENT_SINK, self.unwrap.rx[SLOT_TEST]),
            ("tx", ABSENT_SOURCE, self.wrap.tx[SLOT_TEST]),
            ("status", ABSENT_TAKES, status[SLOT_TEST]),
            ("event", ABSENT_SOURCE, events["test"])])
        self.register_blocks = {"slot": self.registers}
        if SLOT_TEST in users:
            self.register_blocks["net_test"] = self.test_stream
        self.autocsr_exclude = {"registers", "test_stream"}
        self.upstream_crossings = []

        # What the block is given.
        self.slots_rx = self.store.sink
        self.local_rx = self.unwrap.local
        self.slots_tx = self.wrap.wire
        self.linux_local = self.wrap.linux
        self.identity = self.registers.identity
        self.claims = self.registers.claims
        self.slot = {
            SLOT_IQ: SimpleNamespace(tx=self.wrap.tx[SLOT_IQ], rx=self.unwrap.rx[SLOT_IQ],
                                     status=status[SLOT_IQ]),
            SLOT_DOWNMIX: SimpleNamespace(tx=self.wrap.tx[SLOT_DOWNMIX],
                                          status=status[SLOT_DOWNMIX]),
            SLOT_SPECTRUM: SimpleNamespace(tx=self.wrap.tx[SLOT_SPECTRUM],
                                           status=status[SLOT_SPECTRUM]),
        }

        # Each radio slot's set into the port's clock, once, at the
        # record's owner, as its record slot_status_rfic (ARCH-030): held
        # low by an OffHold once cleared, a register with no logic in
        # front of the crossing (CDC-002). Its user begins nothing
        # there while it is low (ARCH-122). A slot whose user is left out
        # has neither, its record the constant 0 (ARCH-131).
        for n, slot in self.slot.items():
            slot.status_rfic = Record(slot_status_rfic)
            if n not in users:
                continue
            hold = OffHold(slowest_clock_sys)
            crossing = BitCrossing("sys", cd_rfic, i=hold.o)
            self.comb += hold.i.eq(status[n].set)
            self.add_module(f"off_hold_{n}", hold)
            self.add_module(f"set_crossing_{n}", crossing)
            self.comb += slot.status_rfic.set.eq(crossing.o)

        # The joins inside: each a registered boundary of the module it
        # comes from, a record, or a constant of Absent's.
        self.comb += [
            self.store.source.connect(self.unwrap.wire),
            self.unwrap.rx[SLOT_TEST].connect(self.test_stream.rx),
            self.test_stream.tx.connect(self.wrap.tx[SLOT_TEST]),
            self.test_stream.status.eq(status[SLOT_TEST]),
            self.unwrap.values_rx.eq(self.registers.values_rx),
            self.wrap.values_tx.eq(self.registers.values_tx),
            self.store.listening.eq(self.registers.listening),
            self.store.event.connect(events["store"]),
            self.unwrap.event.connect(events["rx"]),
            self.unwrap.bytes.connect(events["rx_bytes"]),
            self.wrap.event.connect(events["tx"]),
            self.wrap.bytes.connect(events["tx_bytes"]),
            self.test_stream.event.connect(events["test"]),
        ]
