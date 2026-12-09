#
# start.py: Start, what the downmixers do instant by instant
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
# The downmixers' Start: it decides, for each word of the port's sample_rx,
# when new settings may apply, which instants the downmixers take, and when
# they start from rest. Everything is decided in the clock a word is offered,
# or in any clock while no run is on, from that word and from registers; every
# output is a register.
#
# Its states: SETTLING (`settling`), the 16 clocks after a reset or a stop,
# so that no sample of an instant before the stop reaches the next run's
# first packet; STOPPED (neither); RUNNING (`running`). A word with `rx` 0,
# or any word while slot 2's `status_rfic.set` is low, stops a run
# (ARCH-122); a word with `rx` not 0 at a multiple of 1024 starts one from
# STOPPED when no settings wait and the slot is set.
#
# New settings apply between two packets and at a multiple of 1024
# (REQ-DMX-004): `apply` is raised for one clock when settings are
# pending, the framer is idle and `go` is low, and either no run is on, or
# the word offered is the one before a multiple of 1024, so that the
# multiple's own word meets the new settings with no stage more. The
# downmixers start from rest at the first word offered after a reset, a
# stop, or a time with every downmixer off (REQ-DMX-002): `rest` is owed
# until a word is offered.

from migen import If, Signal
from migen.genlib.misc import WaitTimer
from migen.genlib.record import Record
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.downmix import layouts, model, packets
from bitqan.rfic.layouts import RFIC_SAMPLE_NAMES, sample_rx
from bitqan.slots.layouts import slot_status_rfic

# Clocks in SETTLING: longer than the 11 a sample of an instant before a
# stop takes to leave its downmixer.
DMX_REST_CLOCKS = 16

# The bits of the time below a multiple of 1024.
DMX_BLOCK_BITS = model.PHASE_BITS


class Start(LiteXModule):
    """Decides, instant by instant, what the downmixers do.

    Streams:  `sink`, layout rfic.sample_rx, never waits: the port's
              instants; its `ready` the constant 1 (ARCH-008). `source`, layout
              downmix.instant, never waits: the instants the downmixers
              take, from registers.
    Signals:  `codes` (in): the four codes of the settings in force,
              downmixer n's in bits 3 n + 2 to 3 n; registers of the latch.
              `frames` (in): `frames` of the settings in force.
              `pending` (in): the latch's: settings have arrived that no
              apply has taken yet; a register.
              `idle` (in): the framer has no packet under way, from its
              registers.
              `status_rfic` (in, record slots.slot_status_rfic): slot 2's
              `set` in the port's clock, the copy the slots cross once
              (row 45), a register of theirs; while it is low no run is
              on (ARCH-122, CDC-004).
              `apply` (out): to the latch, high for one clock: in the next
              clock the settings in force are the new ones; a register.
              `framing` (out): a record of layout downmix.framing for the
              framer: `go`, `run`, `time`; registers.
    Registers: none.
    Clock domains: one, `sys` (renamed by the block to the port's clock).
    """

    def __init__(self):
        """Builds the state, `apply`, the instants and the framing."""
        self.sink = stream.Endpoint(sample_rx)
        self.source = stream.Endpoint(layouts.instant)
        self.codes = Signal(packets.DOWNMIXERS * model.CODE_BITS)
        self.frames = Signal(layouts.DMX_COUNT_BITS)
        self.pending = Signal()
        self.idle = Signal()
        self.status_rfic = Record(slot_status_rfic)
        self.apply = Signal()
        self.framing = Record(layouts.framing)

        # What the word W offered in this clock is: `on` (its rx is not 0
        # and slot 2 is set: a slot off is a stop, ARCH-122), `block` (bits
        # 9 to 0 of its time are 0), `eve` (they are 1023: the word before
        # a multiple of 1024).
        sink = self.sink
        self.comb += sink.ready.eq(1)
        word = Signal()
        on = Signal()
        block = Signal()
        eve = Signal()
        low = sink.time[:DMX_BLOCK_BITS]
        self.comb += [
            word.eq(sink.valid),
            on.eq((sink.rx != 0) & self.status_rfic.set),
            block.eq(low == 0),
            eve.eq(low == model.PHASES - 1),
        ]

        # The state: SETTLING after a reset and a stop, for DMX_REST_CLOCKS
        # clocks; then STOPPED; RUNNING from a word with `on` at a multiple
        # of 1024 while no settings wait, to a word without `on`.
        settling = Signal(reset=1)
        running = Signal()
        starts = Signal()
        self.timer = timer = WaitTimer(DMX_REST_CLOCKS - 1)
        self.comb += [
            timer.wait.eq(settling),
            starts.eq(~settling & ~running & word & on & block & ~self.pending & ~self.apply),
        ]
        self.sync += [
            If(running & word & ~on,
                running.eq(0),
                settling.eq(1),
            ).Elif(starts,
                running.eq(1),
            ).Elif(settling & timer.done,
                settling.eq(0),
            ),
        ]

        # apply: once, between packets (idle, go low), never in the clock
        # of an apply or the one after, while `pending` does not yet tell
        # the truth; at once while no run is on, at the eve of a multiple
        # of 1024 while one is (REQ-DMX-004, ARCH-077).
        applied = Signal()
        self.sync += [
            self.apply.eq(self.pending & self.idle & ~self.framing.go & ~self.apply & ~applied
                          & (~running | (word & eve))),
            applied.eq(self.apply),
        ]

        # The instants offered: W's, in the next clock, when it is on, a run
        # is on or starts with it, and some downmixer will take it: a code
        # in force is not 0, or new settings apply in this clock.
        offer = Signal()
        anyone = Signal()
        self.comb += [
            anyone.eq(self.codes != 0),
            offer.eq(word & on & (running | starts) & (anyone | self.apply)),
        ]

        # rest is owed from a reset, while no run is on and while every
        # downmixer is off; the first word offered carries it and pays it
        # (REQ-DMX-002).
        owed = Signal(reset=1)
        self.sync += If(offer,
            owed.eq(0),
        ).Elif(self._rest_owed(running, anyone),
            owed.eq(1),
        )

        # The source's registers: valid with a reset, the payload without
        # and kept while nothing is offered (RST-001, RES-002).
        source = self.source
        payload = [(name, Signal(len(getattr(source, name)), reset_less=True))
                   for name in ("t", "block", "rest", *RFIC_SAMPLE_NAMES)]
        held = dict(payload)
        self.sync += [
            source.valid.eq(offer),
            If(offer,
                held["t"].eq(sink.time[:layouts.DMX_T_BITS]),
                held["block"].eq(block),
                held["rest"].eq(owed),
                *[held[name].eq(getattr(sink, name)) for name in RFIC_SAMPLE_NAMES],
            ),
        ]
        self.comb += [getattr(source, name).eq(signal) for name, signal in payload]

        # The framing: the time of the newest instant offered that begins a
        # frame; `run` the state RUNNING; `go` in every clock run, nothing
        # pending and frames to send.
        framing = self.framing
        time = Signal(len(framing.time), reset_less=True)
        go = Signal()
        self.sync += [
            If(offer & (sink.time[:layouts.DMX_T_BITS] == 0), time.eq(sink.time)),
            go.eq(running & ~self.pending & (self.frames != 0)),
        ]
        self.comb += [
            framing.time.eq(time),
            framing.run.eq(running),
            framing.go.eq(go),
        ]

    @staticmethod
    def _rest_owed(running, anyone):
        """When `rest` becomes owed: no run is on, or every code in force
        is 0. In 2R2T the word that follows an apply that switches every
        downmixer off is not offered, as nobody takes it, so no
        downmixer's `before` learns the code 0; the same settings applied
        again would then go on without a start from rest.

        running: the state RUNNING. anyone: a code in force is not 0.
        Returns the condition."""
        return ~running | ~anyone
