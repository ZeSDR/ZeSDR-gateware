#
# cutter.py: the IQ stream's cutter, instants into packets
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
# The IQ stream's cutter: the instants of sample_rx cut into packets of whole
# sets, one sample a word, each packet with the time of its first set
# (REQ-IQ-001, REQ-IQ-002). Registers alone; the SettingLatch of row 30 and
# crossing 28 are IQStream's.
#
# Its source cannot be held back (ARCH-008): the cutter hands its words to
# the library's FrameCut, whose rule decides what cannot be sent. A packet
# whose word FrameCut cannot take is cut and closed by FrameCut's word of
# `last` and `error`, on which the sys half forgets it and counts it; a
# packet whose first word it cannot take does not begin, and FrameCut's
# word of the refused start counts it there alike (LOSS-001). The settings
# come into force between packets only: `apply` is high whenever no packet
# is under way (REG-001, REG-003). While slot 1 is off, `status_rfic.set`
# low, no tick is taken and no packet begins, and one under way is cut in
# that clock, a stop as at receive switched off at the chip: the cutter
# stands (ARCH-122). It stands too while neither the setting in force nor
# the one arrived to replace it can begin a packet: no channel, or no sets
# outside full duplex (RES-002).

from migen import Cat, If, Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_cut import FrameCut
from bitqan.common.time_base import TIME_BITS
from bitqan.iqstream.layouts import IQ_RX_SETTINGS, IQ_SETS_BITS, plan, rx_sample
from bitqan.rfic.layouts import RFIC_BOTH_CHANNELS, RFIC_CHANNELS, sample_rx
from bitqan.slots.layouts import slot_status_rfic


def able(setting):
    """Whether `setting` (channels, has_sets, duplex) can begin a packet: a
    channel, and sets or full duplex, whose plan gives the sets."""
    return (setting.channels != 0) & (setting.duplex | setting.has_sets)


class Cutter(LiteXModule):
    """Cuts the instants of sample_rx into packets of whole sets.

    Streams:  `sample` (sample_rx, in): the port's words; never waits, its
              `ready` the constant 1 (ARCH-008).
              `plan` (plan, in): the player starts a packet with the
              instant now in `in` (full duplex); one clock, no `ready`.
              `source` (rx_sample, out): a sample a word, `begin` with a
              packet's first, the facts `time`, `sets`, `channels` from
              the first word to the last; a cut packet ends with a word of
              `last` and `error`, a refused start is a word of `begin`,
              `last` and `error`. FrameCut's register; its `ready` is
              crossing 28's.
    Signals:  `setting` (in): `channels`, `sets`, `has_sets`, `duplex`, the
              SettingLatch's `o`, registers in this domain.
              `status_rfic` (in, record slot_status_rfic): slot 1's `set`
              as the slots cross it into this domain (a register of
              theirs, ARCH-030); low, no tick is taken, no packet begins
              and one under way is cut (ARCH-122).
              `arrived` (in): the same four, the SettingLatch's
              `arrived`: the set that comes into force at the next
              `apply`, registers in this domain.
              `apply` (out): high while no packet is under way, to the
              SettingLatch.
    Registers: none of software's.
    Clock domains: one, `sys`, renamed to the port's clock by IQStream.
    """

    def __init__(self):
        """Builds the cutter; it has no parameter."""
        self.sample = stream.Endpoint(sample_rx)
        self.plan = stream.Endpoint(plan)
        self.comb += self.sample.ready.eq(1)
        self.setting = Record([(name, width) for name, width, _ in IQ_RX_SETTINGS])
        self.arrived = Record([(name, width) for name, width, _ in IQ_RX_SETTINGS])
        self.status_rfic = Record(slot_status_rfic)
        self.apply = Signal()
        self.frame_cut = fc = FrameCut(rx_sample)
        self.source = fc.source
        offer = fc.sink

        # `in`: the word of the last tick taken, loaded in a tick only, and
        # whether the clock before was one (RST-001: the word has no
        # reset). A tick is taken only while slot 1 is set, and a packet is
        # under way or a setting can begin one: a channel, and sets or
        # full duplex, whose plan begins with the instant in `in`. The set
        # arrived counts as well as the one in force: it comes into force
        # in the clock a tick is taken, and the plan of that tick's instant
        # follows a clock later, under the new set. So `in` stands while no
        # packet can be (ARCH-122, RES-002); a packet under way has every
        # tick, its closing word among them, whatever the setting says.
        active = Signal()
        word = stream.Endpoint(sample_rx)
        for signal in word.payload.flatten():
            signal.reset_less = True
        can_begin = Signal()
        self.comb += can_begin.eq(able(self.setting) | able(self.arrived))
        takes = self.sample.valid & self.status_rfic.set & (active | can_begin)
        self.sync += [
            word.valid.eq(takes),
            If(takes, word.payload.eq(self.sample.payload)),
        ]

        # The state: a packet under way, RX2's sample of the set in `in`
        # still to go; the packet's channels, its sets still to begin, this
        # one included, and its facts, which go with every word.
        second = Signal()
        mask = Signal(RFIC_CHANNELS, reset_less=True)
        left = Signal(IQ_SETS_BITS, reset_less=True)
        time = Signal(TIME_BITS, reset_less=True)
        sets = Signal(IQ_SETS_BITS, reset_less=True)
        self.comb += self.apply.eq(~active)

        # What a packet would begin with: the channels both the setting and
        # the word have, and the sets, in duplex the plan's. While slot 1
        # is off none begins, and nothing counts (ARCH-122, ARCH-073).
        m = Signal(RFIC_CHANNELS)
        n = Signal(IQ_SETS_BITS)
        self.comb += [
            m.eq(self.setting.channels & word.rx),
            n.eq(Mux(self.setting.duplex, self.plan.sets, self.setting.sets)),
        ]
        # Whether there are sets is a flag beside each count, made where the
        # count is (ARCH-062).
        some = Mux(self.setting.duplex, self.plan.has_sets, self.setting.has_sets)
        begins = Signal()
        self.comb += begins.eq(word.valid & ~active & (m != 0) & some &
                               (~self.setting.duplex | self.plan.valid) & self.status_rfic.set)

        # The set in `in` goes on: of a packet under way, or of one that
        # begins with it. Its channels and its sets left are the packet's;
        # a channel of the packet missing from the word is receive gone off
        # at the chip, the port's closing word, and cuts the packet. So
        # does slot 1 off in any clock of the packet, a word in it or not:
        # slot off is a stop, and no tick of the packet goes untaken
        # (ARCH-122).
        set_mask = Mux(begins, m, mask)
        set_left = Mux(begins, n, left)
        goes_on = Signal()
        missing = Signal()
        slot_off = Signal()
        stops = Signal()
        self.comb += [
            missing.eq(word.valid & active & ~second & ((mask & ~word.rx) != 0)),
            slot_off.eq(~self.status_rfic.set & (second | active)),
            stops.eq(missing | slot_off),
            goes_on.eq(word.valid & ((active & ~stops) | begins)),
        ]

        # The word handed to FrameCut: RX2's sample of the set in `in`,
        # else the set's first sample, RX1's if the packet has it, with
        # `begin` and the new facts on a packet's first word; none in the
        # clock that cuts the packet.
        self.comb += [
            offer.valid.eq((second & ~stops) | goes_on),
            offer.begin.eq(~second & begins),
            offer.error.eq(0),
            If(second,
                offer.data.eq(Cat(word.i1, word.q1)),
                offer.last.eq(~active),
            ).Else(
                offer.data.eq(Mux(set_mask[0], Cat(word.i0, word.q0), Cat(word.i1, word.q1))),
                offer.last.eq((set_left == 1) & (set_mask != RFIC_BOTH_CHANNELS)),
            ),
            offer.time.eq(Mux(offer.begin, word.time, time)),
            offer.sets.eq(Mux(offer.begin, n, sets)),
            offer.channels.eq(Mux(offer.begin, m, mask)),
            fc.stop.eq(stops),
        ]

        # The state moves with the words handed over; a packet that
        # FrameCut cut, that misses a channel or whose slot went off ends
        # here (ARCH-008, ARCH-122).
        self.sync += [
            If(second,
                second.eq(0),
            ).Elif(goes_on,
                If(begins, mask.eq(m), time.eq(word.time), sets.eq(n)),
                left.eq(set_left - 1),
                active.eq(set_left != 1),
                second.eq(set_mask == RFIC_BOTH_CHANNELS),
            ),
            If(stops | fc.cut, active.eq(0), second.eq(0)),
        ]
