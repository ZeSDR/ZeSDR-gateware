#
# classify_rx.py: ReceiveClassifier, a frame from the wire and its outcome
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
# The shared path's receive classifier: it gives every frame from the wire
# exactly one outcome and hands the frame to both receive stores, marked bad,
# with its last word, for the store it is not for (ARCH-011, ARCH-012). It
# stores no frame and never waits: the wire cannot.
#
# Five forward stages delay every word by the checksum unit's four clocks.
# The unit watches stage 0, the light modules stage 3, and the station
# filter, which takes two clocks, stage 2; when a frame's last word is in
# stage 4 all their results hold, the outcome is formed
# and loaded with the word into the output rank, one rank of registers
# that drives both copies. A word on `sink` in clock n is on both copies in
# clock n + 6, every word alike: the classifier adds no gap and removes
# none.
#
# The outcome is the first that holds:
#   1  the MAC's error           bad, bad    net_rx_errors
#   2  not asked for             bad, bad    net_rx_filtered
#   3  names the on-board range  bad, bad    net_rx_local_dropped
#   4  over the port's limit     bad, bad    net_rx_oversize
#   5  claimed for a slot        bad, good   none: a pass
#   6  over Linux's limit        bad, bad    net_linux_rx_dropped
#   7  passed to Linux           good, bad   none: a pass
# (Linux's copy, the slots' copy, the count of the event.)

from migen import If, Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net import frame as net
from bitqan.net import layouts as shared
from bitqan.net.checksum import Checksum
from bitqan.net.claim import Claim
from bitqan.net.length import LengthCount
from bitqan.net.onboard import RangeCheck
from bitqan.net.station import StationFilter

# The delay: five forward stages; the checksum unit watches the first, the
# three light modules the fourth, and the station filter, whose answer
# takes a clock more (ARCH-062), the third.
NET_RX_STAGES = 5
NET_RX_LIGHT_STAGE = 3
NET_RX_STATION_STAGE = NET_RX_LIGHT_STAGE - 1

# The two limits of the length count: the port's, then Linux's.
NET_RX_LIMIT_PORT = 0
NET_RX_LIMIT_LINUX = 1

# What the stages carry of a frame: its payload; the facts are made here.
NET_RX_STAGE = stream.EndpointDescription(net.frame.payload_layout)


class ReceiveClassifier(LiteXModule):
    """Gives every frame from the wire its outcome and hands it to both
    receive stores.

    Streams:  `sink`, of `net.frame`, arriving: `wire_rx`; never waits
              (`ready` is the constant 1); `data`, `be`, `last` are read,
              `error` with the last word alone; no fact.
              `linux`, of `net.frame`, arriving: `linux_rx`; never waits;
              the facts `length` and `csum`.
              `slots`, of `net.frame`, arriving: `slots_rx`; never waits;
              the facts `length`, `slot` and `csum`.
              `event`, of `shared.count_event`: one word for a frame whose
              outcome is counted, from registers; never waits.
              On both copies `error` is high with the last word where the
              frame is not for that store.
    Signals:  in, each compared in the clock a word is watched:
              `station`  Record of `net.station`, from Linux's MAC (its
                         `mac` is not read: `mac` below is);
              `claims`   Record of `net.claims`, from the slots;
              `mac`, `mac_set`, `ip`, `ip_set`, `port_frame_max`,
              `linux_frame_max`  registers of `Registers`.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the classifier; it has no parameter."""
        self.sink = stream.Endpoint(net.frame)
        self.linux = stream.Endpoint(net.frame)
        self.slots = stream.Endpoint(net.frame)
        self.event = stream.Endpoint(shared.count_event)
        self.station = Record(net.station)
        self.claims = Record(net.claims)
        self.mac = Signal(net.NET_MAC_BITS)
        self.mac_set = Signal()
        self.ip = Signal(net.NET_IP_BITS)
        self.ip_set = Signal()
        self.port_frame_max = Signal(net.NET_LENGTH_BITS)
        self.linux_frame_max = Signal(net.NET_LENGTH_BITS)

        stages = self._delay()
        self._watchers(stages)
        self._outcome(stages[-1].source)

    def _delay(self):
        """The five forward stages, each `ready` the constant 1 up to
        `sink` (ARCH-008). Returns the stages."""
        stages = [stream.Buffer(NET_RX_STAGE) for _ in range(NET_RX_STAGES)]
        self.submodules += stages
        self.comb += self.sink.ready.eq(1)
        before = self.sink
        for stage in stages:
            self.comb += [
                before.connect(stage.sink, omit={"ready", "first"} | shared.NET_FACTS),
                stage.source.ready.eq(1),
            ]
            before = stage.source
        return stages

    def _watchers(self, stages):
        """The checksum unit at stage 0, the station filter at stage 2,
        the three light modules at stage 3, each with its settings,
        compared as they stand (ARCH-072)."""
        # The checksum unit watches stage 0, with the number of its word.
        self.checksum = Checksum()
        first = stages[0].source
        self.comb += [*shared.watch_of(self.checksum.watch, first,
                                       shared.word_number(self, first)),
                      self.checksum.watch.valid.eq(first.valid)]

        # The station filter watches stage 2, the three light modules stage
        # 3: all their results hold in the clock after stage 3's word.
        self.station_filter = StationFilter()
        self.range_check = RangeCheck()
        self.claim = Claim()
        self.length_count = LengthCount(2)
        watched = ((NET_RX_STATION_STAGE, [self.station_filter]),
                   (NET_RX_LIGHT_STAGE, [self.range_check, self.claim, self.length_count]))
        for stage, modules in watched:
            word = stages[stage].source
            index = shared.word_number(self, word)
            for module in modules:
                self.comb += [*shared.watch_of(module.watch, word, index),
                              module.watch.valid.eq(word.valid)]

        # Their settings: the station's from Linux's MAC and Registers; the
        # claim's from Registers and from the slots, a slot bound to Linux
        # claiming nothing from the wire (REQ-NET-005); the two limits.
        station = self.station_filter
        claim = self.claim
        self.comb += [
            station.mac.eq(self.mac),
            station.mac_set.eq(self.mac_set),
            station.copy_all.eq(self.station.copy_all),
            station.no_broadcast.eq(self.station.no_broadcast),
            station.multicast_hash.eq(self.station.multicast_hash),
            station.unicast_hash.eq(self.station.unicast_hash),
            station.hash.eq(self.station.hash),
            claim.mac.eq(self.mac),
            claim.mac_set.eq(self.mac_set),
            claim.ip.eq(self.ip),
            claim.ip_set.eq(self.ip_set),
            self.length_count.limit[NET_RX_LIMIT_PORT].eq(self.port_frame_max),
            self.length_count.limit[NET_RX_LIMIT_LINUX].eq(self.linux_frame_max),
        ]
        for n in range(net.NET_SLOT_COUNT):
            entry = net.slot_entry(self.claims, n)
            self.comb += [
                claim.ports[n].eq(entry.port),
                claim.sides[n].eq(~entry.local),
            ]

    def _outcome(self, word):
        """The outcome of a frame whose last word is in stage 4, formed
        from the results that hold in that clock, into the output rank
        with the word, and its event.

        word: stage 4's source."""
        # The outcome's conditions, in the order of the table.
        over = self.length_count.over
        error = word.error
        filtered = ~self.station_filter.asked
        named = self.range_check.named
        oversize = over[NET_RX_LIMIT_PORT]
        claimed = self.claim.claimed
        linux_over = over[NET_RX_LIMIT_LINUX]
        dropped = error | filtered | named | oversize
        to_slots = ~dropped & claimed
        to_linux = ~dropped & ~claimed & ~linux_over
        counted = dropped | ~claimed & linux_over
        count = Mux(error, shared.NET_COUNT_RX_ERRORS,
                Mux(filtered, shared.NET_COUNT_RX_FILTERED,
                Mux(named, shared.NET_COUNT_RX_LOCAL_DROPPED,
                Mux(oversize, shared.NET_COUNT_RX_OVERSIZE, shared.NET_COUNT_LINUX_RX_DROPPED))))

        # The output rank: the word and its facts once for both copies, an
        # error bit a copy (IF-002, IF-003). RST-001: only `valid`
        # has a reset.
        rank = Record([("data", net.NET_DATA_BITS), ("be", net.NET_WORD_SIZE), ("last", 1),
                       ("length", net.NET_LENGTH_BITS), ("slot", net.NET_SLOT_BITS),
                       ("csum", net.NET_CSUM_BITS), ("linux_error", 1), ("slots_error", 1)])
        stream.set_reset_less(rank)
        valid = Signal()
        self.sync += [
            valid.eq(word.valid),
            If(word.valid,
                rank.data.eq(word.data),
                rank.be.eq(word.be),
                rank.last.eq(word.last),
                rank.length.eq(self.length_count.length),
                rank.slot.eq(self.claim.slot),
                rank.csum.eq(self.checksum.csum),
                rank.linux_error.eq(word.last & ~to_linux),
                rank.slots_error.eq(word.last & ~to_slots),
            ),
        ]

        # Both copies from the rank; `fill` tied to 0, and Linux's `slot`.
        for copy, copy_error in ((self.linux, rank.linux_error), (self.slots, rank.slots_error)):
            self.comb += [
                copy.valid.eq(valid),
                copy.last.eq(rank.last),
                copy.data.eq(rank.data),
                copy.be.eq(rank.be),
                copy.error.eq(copy_error),
                copy.length.eq(rank.length),
                copy.csum.eq(rank.csum),
            ]
        self.comb += self.slots.slot.eq(rank.slot)

        # The event, in the clock after the rank is loaded: one word with
        # `amount` 1 for a frame whose outcome is counted (LOSS-001).
        shared.count_event_of(self, self.event, word.valid & word.last & counted, count)
