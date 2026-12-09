#
# classify_tx.py: TransmitClassifier, a frame from Linux and its record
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
# The shared path's transmit classifier: it gives every frame from Linux its
# record (its verdict, its length, the checksums to write) and hands the frame
# to Linux's transmit store with the record at its last word (ARCH-011).
#
# The store takes a record with a frame's last word, and the checksum unit
# has it four clocks after that word. linux_tx can wait (ARCH-013), so
# the classifier keeps a frame's last word back until the unit's `done`:
#   PASS  a word that is not a last one goes to the store, watched in the
#         clock the store takes it; a last word is watched once, in the
#         first clock it is offered, and kept back
#   WAIT  the four clocks to `done`; the verdict and `bad` are registered
#   LAST  the last word is offered with `last` and the record until the
#         store takes it
# A frame costs five clocks more than its words.
#
# The verdict is the first that holds:
#   2  over Linux's limit                   dropped
#   3  names the range, no slot claims it   dropped
#   1  claimed for a slot on the board      to local_rx
#   0  none of the above                    to the wire
# `bad`, a bit of its own: the frame ended with `error`, the DMA gave it
# up; it is forgotten, and counted by Linux's MAC alone.

from migen import If, Mux, Record, Signal
from migen.genlib.fsm import FSM, NextState
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.ready_first_stage import ReadyFirstStage
from bitqan.net import frame as net
from bitqan.net import layouts as shared
from bitqan.net.checksum import Checksum
from bitqan.net.claim import Claim
from bitqan.net.length import LengthCount
from bitqan.net.onboard import RangeCheck

# The checksum unit's results that go into the record as they are, and the
# two that `fill` gates.
NET_TX_VALUES = ("header_value", "packet_word", "packet_high", "packet_value")
NET_TX_FILLS = ("fill_header", "fill_packet")


class TransmitClassifier(LiteXModule):
    """Gives every frame from Linux its record and hands it to the store.

    Streams:  `sink`, of `net.frame`, arriving: `linux_tx`; may wait at any
              word; `data`, `be`, `last` are read, and with the last word
              `error` and the fact `fill`. `ready` is the full register
              stage's.
              `source`, of `shared.stored`, arriving: to `LinuxStore`; `data`
              and `be`, the record with the last word; may wait.
    Signals:  in, each compared in the clock a word is watched:
              `claims`  Record of `net.claims`, from the slots;
              `onboard_mac`, `mac_set`, `linux_frame_max`  registers of
              `Registers`: the slots' MAC on the on-board link, that
              Linux's is set, and Linux's limit.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the classifier; it has no parameter."""
        self.sink = stream.Endpoint(net.frame)
        self.source = stream.Endpoint(shared.stored)
        self.claims = Record(net.claims)
        self.onboard_mac = Signal(net.NET_MAC_BITS)
        self.mac_set = Signal()
        self.linux_frame_max = Signal(net.NET_LENGTH_BITS)

        # The input stage: the full register stage where linux_tx ends
        # (IF-002); its word is the one watched and passed on. The library's
        # ReadyFirstStage, so that the watched word is a register and not a
        # selection of two (ARCH-062); `sink.ready` is a register too.
        self.stage = ReadyFirstStage(net.frame)
        self.comb += self.sink.connect(self.stage.sink)
        word = self.stage.source

        watch = self._watchers(word)
        self._states(word, watch)

    def _watchers(self, word):
        """The checksum unit and the three light modules, all watching the
        input stage's word, with their settings. Returns `watch`, the
        stream they share: its `valid` is driven by the states."""
        watch = stream.Endpoint(shared.watch)
        self.comb += watch.ready.eq(1)
        index = shared.word_number(self, watch)
        self.comb += shared.watch_of(watch, word, index)

        # The four modules; the range check has no setting.
        self.checksum = Checksum()
        self.range_check = RangeCheck()
        self.claim = Claim()
        self.length_count = LengthCount(1)
        for module in (self.checksum, self.range_check, self.claim, self.length_count):
            self.comb += watch.connect(module.watch, omit={"ready"})

        # The claim's settings: the slots' on-board MAC, a register that
        # Registers derives from Linux's, so that no derivation stands in
        # front of the claim's comparison (REG-001), and their on-board
        # address; a slot claims from Linux only while it is bound to Linux
        # (REQ-NET-005).
        claim = self.claim
        self.comb += [
            claim.mac.eq(self.onboard_mac),
            claim.mac_set.eq(self.mac_set),
            claim.ip.eq(net.NET_SDR_IP),
            claim.ip_set.eq(1),
            self.length_count.limit[0].eq(self.linux_frame_max),
        ]
        for n in range(net.NET_SLOT_COUNT):
            entry = net.slot_entry(self.claims, n)
            self.comb += [
                claim.ports[n].eq(entry.port),
                claim.sides[n].eq(entry.local),
            ]
        return watch

    def _states(self, word, watch):
        """PASS, WAIT and LAST: what is watched, what goes to the store,
        and the record with the last word."""
        source = self.source
        checksum = self.checksum
        claimed = self.claim.claimed

        # The verdict and `bad`, registered while the last word waits: the
        # results hold, no further word is watched. RST-001: datapath.
        verdict = Signal(shared.NET_VERDICT_BITS, reset_less=True)
        bad = Signal(reset_less=True)
        decided = Mux(self.length_count.over[0], shared.NET_VERDICT_OVER,
                  Mux(self.range_check.named & ~claimed, shared.NET_VERDICT_UNCLAIMED,
                  Mux(claimed, shared.NET_VERDICT_SLOT, shared.NET_VERDICT_WIRE)))

        # The word to the store, and the record beside it, given with the
        # last word alone and 0 with every other: the watch runs ahead of
        # a word the store holds (`fresh` below), and a held word does not
        # change.
        self.comb += [
            source.data.eq(word.data),
            source.be.eq(word.be),
        ]
        record = [
            source.length.eq(self.length_count.length),
            source.verdict.eq(verdict),
            source.bad.eq(bad),
            source.slot.eq(self.claim.slot),
            *[getattr(source, name).eq(getattr(checksum, name)) for name in NET_TX_VALUES],
            *[getattr(source, name).eq(getattr(checksum, name) & word.fill)
              for name in NET_TX_FILLS],
        ]

        # `fresh`: the stage's word arrived in the clock before. A word is
        # watched once, in its first clock in the stage, whether the store
        # takes it then or not: its watch reads no `ready` of the store, whose
        # queue makes it from its level (ARCH-062). The words are watched in
        # their order all the same: the stage holds one, and the next arrives
        # only once it is taken.
        fresh = Signal()
        self.sync += fresh.eq(self.stage.forward.sink.valid & self.stage.forward.sink.ready)

        self.fsm = fsm = FSM(reset_state="PASS")
        fsm.act("PASS",
            # A word that is not a last one passes; a last word is kept
            # back. Each is watched as it arrives.
            source.valid.eq(word.valid & ~word.last),
            word.ready.eq(source.ready & ~word.last),
            watch.valid.eq(word.valid & fresh),
            If(word.valid & word.last, NextState("WAIT")),
        )
        fsm.act("WAIT",
            # The four clocks to the checksum unit's `done`.
            If(checksum.done, NextState("LAST")),
        )
        fsm.act("LAST",
            # The last word with its record, until the store takes it.
            source.valid.eq(1),
            source.last.eq(1),
            *record,
            word.ready.eq(source.ready),
            If(source.ready, NextState("PASS")),
        )
        self.sync += If(fsm.ongoing("WAIT"),
            verdict.eq(decided),
            bad.eq(word.error),
        )
