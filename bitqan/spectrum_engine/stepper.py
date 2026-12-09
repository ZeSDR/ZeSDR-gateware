#
# stepper.py: Stepper, the scan: the bands in turn, which samples are a frame's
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
# The stepper of the spectrum engine (REQ-SPE-001, ARCH-078, REQ-SPE-003): it
# steps the bands, tells the data port which band to put on CTRL_IN1 to 3 (the
# record `band`), says which samples of the one receive channel are a frame's,
# and runs the chain behind it with `run`. Everything counts samples: words of
# sample_rx whose `rx` is `chan`, the mask the scan started with.
#
# The ten settings are one set (REG-003, ARCH-078): the
# SettingLatch's `o` comes into force only while `apply` is high, in Off
# and in Take, so a scan runs from its first sample to its last with the
# set it began with. A committed `bands` of 0 is the stop and acts at once
# through `halt`, derived once from the latch's registered `arrived`. Slot
# 3 going off is a stop of the same kind (ARCH-122): `halt` takes the
# slots' crossed `status_rfic.set` too, the start needs it high, and a
# scan that starts again once it is high starts from band 0 with the set
# committed meanwhile. The derived registers of a set are made once, in
# Lead's first clock (REG-001), and nothing compares a setting again while
# the scans run.
#
# A stop, by a clock without a word of `chan` or by `halt`, ends the scan
# with that clock's edge: `drive` falls, a frame under way ends with one
# closing word with `last` and `error`, and the engine drains the chain
# until `flight` is 0. `flight` is loaded with 4 M - 1 by the edge that
# takes a frame's first word and keeps `run` high until that frame's last
# bin has left the chain.

from functools import reduce
from operator import or_

from migen import Cat, If, Mux, Record, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import fixed
from bitqan.rfic import layouts as rfic
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS
from bitqan.slots.layouts import slot_status_rfic
from bitqan.spectrum_engine import layouts

# The flight of a frame: 4 M - 1 clocks from its first word, the
# counter's highest value, for every N (3 M + L + 2 is below 4 M).
STEPPER_FLIGHT_FRAMES = 4


class Stepper(LiteXModule):
    """The scan of the spectrum engine.

    Streams:  `sink`, rfic sample_rx: the port's instants, `ready` the
              constant 1 (ARCH-008);
              `source`, spectrum_engine.samples: the frames' samples, a
              word a clock within a frame, a clock after their words of
              `sink`. Neither waits.
    Signals:  `settings` (in): `bands`, `dwell`, `delay`, `scan_wait`, the
              SettingLatch's `o`; `arrived_bands` (in), the latch's
              `arrived.bands`; `pending` (in), the latch's;
              `status_rfic` (in, record slot_status_rfic): slot 3's `set`
              in the port's clock, the slots' crossed copy, a register of
              their crossing, low while the slot is off and no scan runs
              (ARCH-122); `apply` (out),
              to the latch: high in Off and Take, a register, 1 after a
              reset; `band` (out): the record `band`, registers; `run`
              (out): a position of the grid is decided in this clock, a
              register.
    Registers: none of the bus.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two.
    """

    def __init__(self, n):
        """Builds the stepper; the argument is the class's."""
        fixed.check_n(n)
        size = 2**n
        samples_bits = layouts.SPECTRUM_SAMPLES_BITS
        self.sink = sink = stream.Endpoint(rfic.sample_rx)
        self.source = source = stream.Endpoint(layouts.samples)
        self.settings = Record([(name, width) for name, width, _ in layouts.settings(n)
                                if name in ("bands", "dwell", "delay", "scan_wait")])
        self.arrived_bands = Signal(layouts.SPECTRUM_BANDS_BITS)
        self.pending = Signal()
        self.status_rfic = Record(slot_status_rfic)
        self.apply = Signal(reset=1)
        self.band = Record(rfic.band)
        self.run = Signal()

        # The word of sample_rx is taken when it is of the scan's channel;
        # `halt` is the stop, a register of the arrived `bands` and of slot
        # 3's crossed `set` (ARCH-078, ARCH-122).
        chan = Signal(rfic.RFIC_CHANNELS)
        halt = Signal()
        taken = Signal()
        self.comb += [sink.ready.eq(1), taken.eq(sink.valid & (sink.rx == chan))]
        self.sync += halt.eq((self.arrived_bands == 0) | ~self.status_rfic.set)
        stop = ~taken | halt

        # The registers derived once from the set in force, in Lead's
        # first three clocks (REG-001).
        lead_first, lead_second, lead_third = Signal(), Signal(), Signal()
        derived = self._derive(n, lead_first, lead_second, lead_third)

        # The counters: the words left in Settle, Rest or Wait, the
        # sample's place in its frame, the frames left in the dwell, the
        # words of Lead, and the flight. `left` and `todo` are loaded with
        # the count less 2, which Lead derived, and end at -1, so that a
        # load is a selection of registers and no subtraction (RES-001):
        # every count loaded is at least 1 where it is loaded
        # (`has_settle`, `has_rest`, `has_wait`, `framed`).
        left = Signal((samples_bits + 1, True), reset_less=True)
        k = Signal(n, reset_less=True)
        todo = Signal((samples_bits - n + 1, True), reset_less=True)
        lead = Signal(2, reset_less=True)
        flight = Signal(n + 2)
        flight_next = Signal(n + 2)
        first_word = Signal()
        self.comb += If(first_word, flight_next.eq(STEPPER_FLIGHT_FRAMES * size - 1)).Elif(
            flight != 0, flight_next.eq(flight - 1)).Else(flight_next.eq(0))
        self.sync += flight.eq(flight_next)

        # `left` counts down in Settle, Rest and Wait, the only states that
        # read it, until its last; everywhere else, and at its last, it is
        # loaded with the count of the next of them that can follow, chosen by
        # the state and registers alone (`ahead`, below), so that no decision
        # of the state stands in front of it (ARCH-062). The registers it is
        # loaded from change in Lead alone, so it is still while the engine is
        # off (RES-002, ARCH-028).
        counting = Signal()
        ahead_rest, ahead_wait = Signal(), Signal()
        self.sync += [
            If(counting & ~left[-1], left.eq(left - 1),
            ).Elif(ahead_rest, left.eq(derived["rest2"]),
            ).Elif(ahead_wait, left.eq(derived["wait2"]),
            ).Else(left.eq(derived["settle2"])),
        ]
        k_last = Signal(reset_less=True)

        # `left` and `todo` at their last: each holds its count less 2, a
        # bit wider and signed, so that a count of 1 is -1 and its last
        # is its sign bit, which the states that end on it read with no
        # comparison (ARCH-062). Lead derived the values less 2.
        last_left = left[-1]
        last_todo = todo[-1]

        # The source: a frame's sample a clock after its word; the facts
        # with its first; a closing word after a stop in a frame.
        sample = Signal(2 * RFIC_SAMPLE_BITS)
        self.comb += sample.eq(Mux(chan == rfic.RFIC_CHANNEL_2, Cat(sink.i1, sink.q1),
                                   Cat(sink.i0, sink.q0)))
        offer = Signal()
        close = Signal()
        self.sync += [
            source.valid.eq(offer | close),
            If(offer,
                Cat(source.i, source.q).eq(sample),
                source.last.eq(k_last),
                source.error.eq(0),
                If(k == 0, source.time.eq(sink.time), source.band.eq(self.band.band)),
            ),
            If(close, source.last.eq(1), source.error.eq(1)),
        ]

        # Whether the dwell under way is the scan's last band: a register set
        # with its band, from registers Lead derived, so that the end of a
        # dwell compares no band (ARCH-062).
        at_last = Signal(reset_less=True)

        # A dwell begins: its band, then Settle or its first frame.
        def begin_dwell(band, last):
            """The statements that begin the dwell of `band`; `last`
            says whether it is the scan's last band."""
            return [
                NextValue(self.band.band, band),
                NextValue(at_last, last),
                If(derived["has_settle"],
                    NextState("SETTLE"),
                ).Else(
                    NextState("FRAME"),
                ),
            ]

        # A dwell is over: the next band's, or the scan is over: Change
        # for a set that waits, else the scan wait, else the next scan.
        dwell_over = If(~at_last,
            *begin_dwell(self.band.band + 1, self.band.band == derived["before_last"]),
        ).Elif(self.pending,
            NextState("CHANGE"),
        ).Elif(derived["has_wait"],
            NextState("WAIT"),
        ).Else(
            *begin_dwell(0, derived["one_band"]),
        )

        # A stop: `drive` falls, a frame under way is closed, the chain
        # drains.
        def stopped(*normal):
            """`normal`, unless the clock stops the scan."""
            return If(stop,
                NextValue(self.band.drive, 0), NextState("DRAIN"),
            ).Else(*normal)

        self.fsm = fsm = FSM(reset_state="OFF")

        # Off: the set follows what arrives; a word of one channel with a
        # `bands` that is not 0, nothing pending and slot 3 set starts the
        # engine. The start reads `status_rfic` itself, not `halt`, which
        # follows it a clock later: no scan starts in the clock the slot
        # goes off (ARCH-122).
        start = Signal()
        self.comb += start.eq(
            sink.valid & ((sink.rx == rfic.RFIC_CHANNEL_1) | (sink.rx == rfic.RFIC_CHANNEL_2)) &
            (self.settings.bands != 0) & ~self.pending & self.status_rfic.set)
        fsm.act("OFF",
            If(start,
                NextValue(chan, sink.rx), NextValue(self.band.band, 0),
                NextValue(self.band.drive, 1), NextValue(lead, 0), NextState("LEAD"),
            ),
        )

        # Lead: four words before the first dwell, positions decided and
        # nothing taken.
        fsm.act("LEAD", stopped(
            NextValue(lead, lead + 1),
            If(lead == layouts.SPECTRUM_LEAD - 1, *begin_dwell(0, derived["one_band"])),
        ))

        # Settle: the delay, or a dwell without a frame.
        fsm.act("SETTLE", stopped(
            If(last_left,
                If(derived["framed"],
                    NextState("FRAME"),
                ).Else(dwell_over),
            ),
        ))

        # Frame: sample k of a frame, offered on the source.
        fsm.act("FRAME",
            If(stop,
                close.eq(k != 0), NextValue(self.band.drive, 0), NextState("DRAIN"),
            ).Else(
                offer.eq(1),
                first_word.eq(k == 0),
                If(k_last & last_todo,
                    If(derived["has_rest"],
                        NextState("REST"),
                    ).Else(dwell_over),
                ),
            ),
        )

        # Rest: the dwell's words behind its last frame.
        fsm.act("REST", stopped(
            If(last_left, dwell_over),
        ))

        # Wait: the scan wait, the band left at the last; a set that waits
        # ends it.
        fsm.act("WAIT", stopped(
            If(self.pending,
                NextState("CHANGE"),
            ).Elif(last_left, *begin_dwell(0, derived["one_band"])),
        ))

        # Change: the chain empties, so that no bin of the old set meets
        # the new.
        fsm.act("CHANGE", stopped(If(flight == 0, NextState("TAKE"))))

        # Take: the new set comes into force; Lead, or Off for a `bands`
        # of 0.
        fsm.act("TAKE", stopped(
            If(~self.pending,
                If(self.settings.bands != 0,
                    NextValue(self.band.band, 0), NextValue(lead, 0), NextState("LEAD"),
                ).Else(
                    NextValue(self.band.drive, 0), NextState("OFF"),
                ),
            ),
        ))

        # Drain: the engine is off; Off once the chain is empty.
        fsm.act("DRAIN", If(flight == 0, NextState("OFF")))

        # Lead's first clock, for the derived registers; the states in
        # which `left` counts.
        self.comb += [
            lead_first.eq(fsm.ongoing("LEAD") & (lead == 0)),
            lead_second.eq(fsm.ongoing("LEAD") & (lead == 1)),
            lead_third.eq(fsm.ongoing("LEAD") & (lead == 2)),
        ]

        # Registers beside the state, each high in its states, set by the
        # edge that enters them, so that `left`'s choice decodes no state
        # (ARCH-062): the states in which `left` counts; Frame; Lead and
        # Wait.
        def within(*states):
            """A register, high while the machine is in one of `states`."""
            flag = Signal()
            self.sync += flag.eq(reduce(or_, [
                fsm.before_entering(name) | (fsm.ongoing(name) & ~fsm.before_leaving(name))
                for name in states]))
            return flag

        in_frame, in_lead_or_wait = within("FRAME"), within("LEAD", "WAIT")

        # `todo`, the frames left in the dwell, and `k`, the sample's place
        # in its frame, with `k_last`, a register with it, k at M - 1, so
        # that a frame's last word compares nothing. Frame alone reads
        # them; outside it `todo` is loaded with a dwell's frames and `k`
        # is 0. In Frame `k` steps with every clock, wrapping at M, and
        # `todo` counts down at a frame's last word, and is loaded again at
        # the dwell's last, where a dwell without Settle goes from Frame to
        # Frame. A stop leaves Frame for Drain, and no dwell begins but in
        # Frame or through a state outside it, so what a stop's clock
        # loads is never read. So the counters read registers alone, not
        # the stop, a word's channel, nor the state's decisions (ARCH-062).
        # The registers they are loaded from change
        # in Lead alone, so they are still while the engine is off
        # (RES-002, ARCH-028).
        self.sync += [
            If(~in_frame | k_last & last_todo,
                todo.eq(derived["frames2"]),
            ).Elif(k_last,
                todo.eq(todo - 1),
            ),
            If(~in_frame,
                k.eq(0), k_last.eq(0),
            ).Else(
                k.eq(k + 1), k_last.eq(k == size - 2),
            ),
        ]
        self.comb += counting.eq(within("SETTLE", "REST", "WAIT"))

        # `ahead`: which count the next state that counts begins with.
        # From Frame, Rest if the dwell has one; else, from every state
        # but Lead and Wait, whose next is a dwell's start, the scan wait
        # if the dwell under way is the scan's last and there is one;
        # else Settle. Where the scan goes to no state that counts (a
        # frame, Change, a stop), what is loaded is never read.
        self.comb += [
            ahead_rest.eq(in_frame & derived["has_rest"]),
            ahead_wait.eq(~in_lead_or_wait & at_last & derived["has_wait"]),
        ]

        # `apply` high in Off and Take, and `run` in Lead and in flight:
        # registers of the next state. `apply` is written out by the
        # states that stay in or enter Off or Take, each by its own
        # condition, so that it does not wait for the whole of the next
        # state's logic (ARCH-062): Off stays without a start, Take stays
        # while a set waits and goes to Off for a `bands` of 0, Drain and
        # Change go on once the chain is empty; a stop leaves for Drain.
        ongoing = fsm.ongoing
        self.sync += [
            self.apply.eq((ongoing("OFF") & ~start) |
                          (ongoing("TAKE") & ~stop & (self.pending | (self.settings.bands == 0))) |
                          (ongoing("DRAIN") & (flight == 0)) |
                          (ongoing("CHANGE") & ~stop & (flight == 0))),
            self.run.eq(fsm.before_entering("LEAD") |
                        (fsm.ongoing("LEAD") & ~fsm.before_leaving("LEAD")) |
                        (flight_next != 0)),
        ]

    def _derive(self, n, first, second, third):
        """The registers the scans count with, derived from the set in
        force in three steps, so that no path holds a subtraction and
        the comparisons behind it (ARCH-062): the dwell less the delay in
        a clock with `first`, Lead's first; what follows from it with
        `second`, Lead's second; each count loaded less 2 with `third`,
        Lead's third. Lead's last, which first reads them, is a
        clock later. Returns them by name."""
        size = 2**n
        bits = layouts.SPECTRUM_SAMPLES_BITS
        settings = self.settings
        out = {
            "last_band": Signal(rfic.RFIC_BAND_BITS, reset_less=True),
            "before_last": Signal(rfic.RFIC_BAND_BITS, reset_less=True),
            "one_band": Signal(reset_less=True),
            "framed": Signal(reset_less=True),
            "settle": Signal(bits, reset_less=True),
            "frames": Signal(bits - n, reset_less=True),
            "rest": Signal(n, reset_less=True),
            "has_settle": Signal(reset_less=True),
            "has_rest": Signal(reset_less=True),
            "has_wait": Signal(reset_less=True),
            "settle2": Signal((bits + 1, True), reset_less=True),
            "rest2": Signal((n + 1, True), reset_less=True),
            "wait2": Signal((bits + 1, True), reset_less=True),
            "frames2": Signal((bits - n + 1, True), reset_less=True),
        }

        # The dwell less the delay, 33 bits and a sign, a register of
        # the first step: a delay above the dwell is not framed; the
        # frames and the rest are its upper and lower bits.
        diff = Signal((bits + 1, True), reset_less=True)
        framed = Signal()
        self.comb += framed.eq(diff >= size)
        bands = settings.bands
        self.sync += If(first,
            diff.eq(settings.dwell - settings.delay),
            out["last_band"].eq(Mux(bands > layouts.SPECTRUM_BANDS, layouts.SPECTRUM_BANDS,
                                    bands) - 1),
            out["has_wait"].eq(settings.scan_wait != 0),
            out["wait2"].eq(settings.scan_wait - 2),
        )

        # The second step: what the difference decides.
        self.sync += If(second,
            out["framed"].eq(framed),
            out["settle"].eq(Mux(framed, settings.delay,
                                 Mux(settings.dwell == 0, 1, settings.dwell))),
            out["frames"].eq(diff[n:]),
            out["rest"].eq(Mux(framed, diff[:n], 0)),
            out["has_settle"].eq(~framed | (settings.delay != 0)),
            out["has_rest"].eq(framed & (diff[:n] != 0)),
            # The band before the last, which a dwell's end compares the
            # band under way with; whether the scan has one band.
            out["before_last"].eq(out["last_band"] - 1),
            out["one_band"].eq(out["last_band"] == 0),
        )

        # The third step: each count the dwells load, less 2, so that its
        # end is the counter's sign (the counters above).
        self.sync += If(third,
            out["settle2"].eq(out["settle"] - 2),
            out["rest2"].eq(out["rest"] - 2),
            out["frames2"].eq(out["frames"] - 2),
        )
        return out
