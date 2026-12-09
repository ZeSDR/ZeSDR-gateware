#
# setting_latch.py: SettingLatch, a set of settings committed with one write
#   and in force at an instant its block chooses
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
# The library's SettingLatch: the one mechanism behind every commit register
# of the design (REG-003, ARCH-056). Software writes the settings at any time;
# a commit takes them as they stand into the committed set; the set crosses, if
# it must, on a ValueCrossing; it comes into force, all fields in one clock, in
# a clock in which the block raises `apply`.
#
# Its forms are chosen when it is built, as they change what it is made of:
# `with_commit` off for settings that have no rank of their own (the
# committed set is then `i` itself: settings that follow every write, or a
# value its block derives into one register and keeps between its own
# commits), `with_apply` off for settings in force as soon as they arrive,
# `with_pending` on for a block that waits for a set to apply (a scan's
# start, an instant between packets).
#
# `pending` is a flag, not a comparison of the arrived set with the set in
# force (RES-001): an arrival sets it and `apply` clears it. A commit
# is made known by a mark of one bit that crosses with the set. With two
# domains the mark flips in the clock the crossing takes its word, if a
# commit came since the word before (`fresh`): so one flip a delivery at
# most, and no number of commits between two deliveries can flip it back
# unseen. In one domain it flips with each commit. The first set after the
# destination's reset counts as an arrival, as it may differ from the all
# zero `o`.

from itertools import accumulate

from migen import Cat, If, Module, Record, Signal

from bitqan.common.value_crossing import ValueCrossing


class SettingLatch(Module):
    """A set of settings committed with one write and in force together.

    Parameters:
        layout:      the settings: a list of (name, width, reset value), the
                     registers' own.
        cd_from:     the domain the settings are written in (sys).
        cd_to:       the domain they are used in; may be cd_from.
        with_commit: the committed set is a rank of its own, taken at
                     `commit`; off: `i` is the committed set.
        with_apply:  the block chooses the instant; off: a set is in force
                     as soon as it arrives.
        with_pending: with `with_apply`, the block reads `pending`.

    Signals:
        i.<name> (in, cd_from):   the settings as written, registers'
                                  outputs.
        commit (1, in, cd_from):  with `with_commit` or `with_pending`:
                                  high for a clock, the settings as they
                                  stand are the set. Without `with_commit`
                                  it takes nothing: it marks the clock in
                                  which `i` takes a new set, for
                                  `pending`.
        apply (1, in, cd_to):     with `with_apply`: high in a clock in
                                  which a change is harmless.
        o.<name> (out, cd_to):    the settings in force; all 0 until the
                                  first apply.
        arrived.<name> (out, cd_to): the committed set as it has arrived.
        pending (1, out, cd_to):  a set has arrived that the last apply did
                                  not take: a commit, or the first set
                                  after the destination's reset; a
                                  register, so it follows the arrival a
                                  clock late. With `with_pending` only.

    No stream, no register of its own: the block's register module drives
    `i` and `commit`. Clock domains: cd_from and cd_to.
    """

    def __init__(self, layout, cd_from, cd_to, with_commit=True, with_apply=True,
                 with_pending=False):
        """Builds the latch; the parameters are the class's."""
        crossing = cd_from != cd_to
        if not (crossing or with_commit or with_apply):
            raise ValueError("in one domain without commit and apply there is nothing to latch")
        if with_pending and not with_apply:
            raise ValueError("a set is pending only until an apply")
        fields = [(name, width) for name, width, _ in layout]
        self.i = Record(fields)
        self.o = Record(fields)
        self.arrived = Record(fields)
        offsets = list(accumulate((width for _, width in fields), initial=0))
        written = Cat(*[getattr(self.i, name) for name, _ in fields])
        resets = sum(reset << offset for (_, _, reset), offset in zip(layout, offsets))
        sync_from = getattr(self.sync, cd_from)
        sync_to = getattr(self.sync, cd_to)
        if with_commit or with_pending:
            self.commit = Signal()

        # The committed set: taken in the clock of `commit`, held between
        # commits whatever is written; after a reset, the registers' reset
        # values. Without a commit register it is `i` itself.
        committed = written
        if with_commit:
            committed = Signal(len(written), reset=resets)
            sync_from += If(self.commit, committed.eq(written))

        # The mark of a commit, beside the set, for `pending`: flipped with
        # each commit in one domain; across two, flipped in the clock the
        # crossing takes its word if a commit came since the word before.
        word = committed
        if with_pending:
            mark = Signal()
            sent_mark = mark
            if crossing:
                fresh = Signal()
                sent_mark = Signal()
                self.comb += sent_mark.eq(mark ^ fresh)
            else:
                sync_from += If(self.commit, mark.eq(~mark))
            word = Cat(committed, sent_mark)

        # Its arrival: across the ValueCrossing, applied only once it is
        # valid after the destination's reset (ARCH-079); in one domain
        # the committed set itself.
        arrived, valid = word, 1
        if crossing:
            self.submodules.crossing = ValueCrossing(len(word), cd_from, cd_to)
            self.comb += self.crossing.i.eq(word)
            arrived, valid = self.crossing.o, self.crossing.valid
            if with_pending:
                sync_from += If(self.crossing.taken,
                    mark.eq(sent_mark), fresh.eq(self.commit),
                ).Else(
                    fresh.eq(fresh | self.commit),
                )

        # The set in force: all fields in the clock of `apply`. In one
        # domain without `apply` it is the committed set itself.
        in_force = arrived[:len(written)]
        if with_apply or crossing:
            in_force = Signal(len(written))
            take = valid
            if with_apply:
                self.apply = Signal()
                take = self.apply & valid
            sync_to += If(take, in_force.eq(arrived[:len(written)]))

        # `pending`: set by an arrival (the mark changed, or the first valid
        # clock after a reset), cleared by an apply that takes the set.
        if with_pending:
            self.pending = Signal()
            seen = Signal()
            was_valid = Signal()
            arrival = Signal()
            self.comb += arrival.eq(valid & ((arrived[-1] != seen) | ~was_valid))
            sync_to += [
                seen.eq(arrived[-1]),
                was_valid.eq(valid),
                self.pending.eq(~take & (self.pending | arrival)),
            ]

        # The fields, out of the words.
        for (name, width), offset in zip(fields, offsets):
            self.comb += [
                getattr(self.o, name).eq(in_force[offset:offset + width]),
                getattr(self.arrived, name).eq(arrived[offset:offset + width]),
            ]
