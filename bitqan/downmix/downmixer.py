#
# downmixer.py: Downmixer, one downmixer: oscillator, mixer and CIC filter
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
# One downmixer (REQ-DMX-001, -002): for every instant it takes, the
# oscillator's phase, the mixer's product and the filter's integrators; at
# every instant that is a multiple of its decimation, a sample. It gives
# model.py's values exactly (REQ-DMX-001); every width and constant is the
# model's. The oscillator, the mixer and the filter stay in this package
# (ARCH-026). Its stages, counted from the clock a word is offered at `sink`
# (clock 0):
#
#   1      the input registers: the phase, the channel's sample, the flags
#          restart, out and frame; the phase is offered to the table
#   2, 3   the table's memory, then its output register: `wave`
#   4      the DSP48s' input registers: `wave` and the sample
#   5      the four products, in DSP48
#   6      I' and Q', rounded half up to 4 fractional bits
#   7      the integrators hold the instant; with `out` the first comb
#   8-10   the second, third and fourth comb, one a clock
#   11     the fourth comb's result, rounded and shifted
#   12     the sample at `source`
#
# Two registers stand between the table's memory and the products, its
# output register and the DSP48s' input registers: synthesis may move
# one into an element's product register, and the other stays at the
# elements' pins or in the tile (ARCH-089, IF-002).
#
# Each stage's registers load only when the stage before holds an
# instant: a valid bit travels with the data from clock 1 to clock 6, so
# a downmixer whose code is 0 changes none of its datapath registers and
# its DSP48 have their clock enables low (REQ-DMX-003, RES-002). Only
# the valid bits and the combs' state machine have a reset (RST-001).

from migen import Case, Cat, If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.downmix import layouts, model
from bitqan.dsp import fixed
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS

# A product of a sample and a coefficient.
DMX_PRODUCT_BITS = RFIC_SAMPLE_BITS + fixed.COEF_BITS

# The combs' steps: one a stage, the first in the clock the integrators
# hold the instant.
DMX_COMB_STEP_BITS = (model.STAGES - 1).bit_length()


def signed(bits):
    """A signed datapath register or wire of `bits` bits, without a
    reset."""
    return Signal((bits, True), reset_less=True)


class Downmixer(LiteXModule):
    """One downmixer.

    Streams:  `sink`, layout downmix.instant, never waits: the instants
              offered to all four. `phase`, layout downmix.phase, never
              waits: to its port of a table. `wave`, layout downmix.wave:
              that port's cos and sin, two clocks after the phase; its
              `valid` and `ready` are not used, the downmixer's own valid
              bits stand beside it. `source`, layout downmix.sample, never
              waits, its payload holds until the next word, at least four
              clocks later.
    Signals:  `code`, `channel`, `k` (in): its settings in force, fields
              of the latch's registers: log2 of the decimation (0: off),
              the channel (0 RX1, 1 RX2), the band's centre in steps of fs
              / 1024.
    Registers: none.
    Clock domains: one, `sys` (renamed by the block to the port's clock).
    """

    def __init__(self):
        """Builds the downmixer's stages."""
        self.sink = stream.Endpoint(layouts.instant)
        self.phase = stream.Endpoint(layouts.phase)
        self.wave = stream.Endpoint(layouts.wave)
        self.source = stream.Endpoint(layouts.sample)
        self.code = Signal(model.CODE_BITS)
        self.channel = Signal()
        self.k = Signal(model.PHASE_BITS)

        sample = self._input()
        mixed = self._mixer(*sample)
        values = self._filter(*mixed)
        self._output(*values)

    def _input(self):
        """Clock 0 to 1: the word taken into the input registers, the
        phase offered to the table. Returns the sample and the flags of
        clock 3, beside the table's word: (valid, i, q, restart, out,
        frame)."""
        sink = self.sink

        # A word is taken if the downmixer is on (REQ-DMX-003).
        taken = Signal()
        self.comb += taken.eq(sink.valid & (self.code != 0))

        # The flags of the instant: `restart` if it carries `rest` or the
        # settings differ from those of the word before (REQ-DMX-002);
        # `out` if it is a multiple of the decimation; `frame` if of 32.
        settings = Signal(model.CODE_BITS + 1 + model.PHASE_BITS)
        before = self._before = Signal(len(settings), reset_less=True)
        mask = Signal(model.CODE_MAX)
        self.comb += [
            settings.eq(Cat(self.code, self.channel, self.k)),
            Case(self.code, {**{c: mask.eq(2**c - 1)
                                for c in range(model.CODE_MIN, model.CODE_MAX + 1)},
                             "default": mask.eq(0)}),
        ]
        self.sync += If(sink.valid, before.eq(settings))

        # The input registers. The phase is k t modulo 1024: 0 at a
        # multiple of 1024, else the phase before plus k, as the instants
        # taken are consecutive (REQ-DMX-002).
        valid = Signal()
        phase = Signal(model.PHASE_BITS, reset_less=True)
        i, q = signed(RFIC_SAMPLE_BITS), signed(RFIC_SAMPLE_BITS)
        restart, out, frame = (Signal(reset_less=True) for _ in range(3))
        self.sync += [
            valid.eq(taken),
            If(taken,
                phase.eq(Mux(sink.block, 0, phase + self.k)),
                i.eq(Mux(self.channel, sink.i1, sink.i0)),
                q.eq(Mux(self.channel, sink.q1, sink.q0)),
                restart.eq(sink.rest | (settings != before)),
                out.eq((sink.t & mask) == 0),
                frame.eq(sink.t == 0),
            ),
        ]
        self.comb += [
            self.phase.valid.eq(valid),
            self.phase.phase.eq(phase),
        ]

        # Clocks 2 and 3: the sample and the flags move beside the table's
        # two registers.
        stage = (valid, i, q, restart, out, frame)
        for _ in range(2):
            stage = self._delay(stage)
        return stage

    def _delay(self, stage):
        """One stage more for (valid, i, q, restart, out, frame): the valid
        bit with a reset, the rest loaded with it. Returns the next
        stage."""
        valid, *data = stage
        after = [Signal()] + [Signal.like(d, reset_less=True) for d in data]
        self.sync += [
            after[0].eq(valid),
            If(valid, *[a.eq(d) for a, d in zip(after[1:], data)]),
        ]
        return tuple(after)

    def _mixer(self, valid, i, q, restart, out, frame):
        """Clocks 3 to 6: the DSP48s' input registers, the four products,
        then I' and Q' rounded half up. Returns (valid, I', Q', restart,
        out, frame) of clock 6."""
        # Clock 4: the table's word as signed numbers, in the elements'
        # input registers, the second rank behind the table's output
        # register, the sample and the flags beside it (ARCH-089, IF-002).
        cos, sin = signed(fixed.COEF_BITS), signed(fixed.COEF_BITS)
        self.sync += If(valid,
            cos.eq(self.wave.cos),
            sin.eq(self.wave.sin),
        )
        valid4, i4, q4, *flags4 = self._delay((valid, i, q, restart, out, frame))

        # Clock 5: the products, each in a DSP48's register.
        products = [signed(DMX_PRODUCT_BITS) for _ in range(4)]
        i_cos, q_sin, q_cos, i_sin = products
        stage5 = self._delay((valid4, *flags4))
        self.sync += If(valid4,
            i_cos.eq(i4 * cos),
            q_sin.eq(q4 * sin),
            q_cos.eq(q4 * cos),
            i_sin.eq(i4 * sin),
        )

        # Clock 6: I' = (I cos + Q sin + 2^12) >> 13, Q' likewise.
        half = 1 << (model.MIX_SHIFT - 1)
        sum_i, sum_q = signed(DMX_PRODUCT_BITS + 1), signed(DMX_PRODUCT_BITS + 1)
        y_i, y_q = signed(model.MIX_BITS), signed(model.MIX_BITS)
        self.comb += [
            sum_i.eq(i_cos + q_sin + half),
            sum_q.eq(q_cos - i_sin + half),
        ]
        valid5 = stage5[0]
        stage6 = self._delay(stage5)
        self.sync += If(valid5,
            y_i.eq(sum_i[model.MIX_SHIFT:model.MIX_SHIFT + model.MIX_BITS]),
            y_q.eq(sum_q[model.MIX_SHIFT:model.MIX_SHIFT + model.MIX_BITS]),
        )
        valid6, restart6, out6, frame6 = stage6
        return valid6, y_i, y_q, restart6, out6, frame6

    def _filter(self, valid, y_i, y_q, restart, out, frame):
        """Clocks 6 to 11: the integrators, then the four combs one a clock.
        Returns (done, the two comb values, frame): `done` is high in the
        clock the fourth comb's result stands, clock 11."""
        stages = model.STAGES

        # Clock 7: the integrators, each adding what the stage before held
        # before this instant; from rest a0 takes the mixer's value and
        # the others 0.
        accs = [[Signal((model.ACC_BITS, True), reset_less=True, attr={("use_dsp", "yes")})
                 for _ in range(stages)] for _ in range(2)]
        for a, y in zip(accs, (y_i, y_q)):
            self.sync += If(valid,
                If(restart,
                    a[0].eq(y),
                    *[a[n].eq(0) for n in range(1, stages)],
                ).Else(
                    a[0].eq(a[0] + y),
                    *[a[n].eq(a[n] + a[n - 1]) for n in range(1, stages)],
                ),
            )

        # The instant at the integrators: `start` if it is an output's, with
        # its restart and its frame mark.
        start = Signal()
        rested = Signal(reset_less=True)
        framed = Signal(reset_less=True)
        self.sync += [
            start.eq(valid & out),
            If(valid, rested.eq(restart), framed.eq(frame)),
        ]

        # The combs' state machine: the first comb in the clock of `start`,
        # the others in the three after (`busy`, `step` 1 to 3). REST is
        # `busy` low.
        busy = Signal()
        step = Signal(DMX_COMB_STEP_BITS)
        done = Signal()
        work = Signal()
        fresh = Signal(reset_less=True)         # This output is a start's.
        frame_out = Signal(reset_less=True)
        self.comb += work.eq(start | busy)

        # Whether the combs work on a start's output, `rested` in the clock of
        # `start` and `fresh` after it: a register, made a clock ahead from
        # what `start`, `rested` and `fresh` take, so that no choice stands in
        # front of the combs' subtractors (ARCH-062).
        first = Signal(reset_less=True)
        self.sync += first.eq(Mux(valid & out, restart, Mux(start, rested, fresh)))
        self.sync += [
            If(start,
                busy.eq(1),
                step.eq(1),
                fresh.eq(rested),
                frame_out.eq(framed),
            ).Elif(busy,
                step.eq(step + 1),
                If(step == stages - 1, busy.eq(0)),
            ),
            done.eq(busy & (step == stages - 1)),
        ]

        # The combs, one subtractor a component: each takes its delay from
        # the ring's head (0 in a start's first sample) and puts its input
        # at the tail; the ring turns once a sample.
        values = []
        for a in accs:
            value = signed(model.ACC_BITS)
            ring = [signed(model.ACC_BITS) for _ in range(stages)]
            into = signed(model.ACC_BITS)
            delay = signed(model.ACC_BITS)
            self.comb += [
                into.eq(Mux(start, a[-1], value)),
                delay.eq(Mux(first, 0, ring[0])),
            ]
            self.sync += If(work,
                value.eq(into - delay),
                *[ring[n].eq(ring[n + 1]) for n in range(stages - 1)],
                ring[-1].eq(into),
            )
            values.append(value)
        return done, values[0], values[1], frame_out

    def _output(self, done, value_i, value_q, frame):
        """Clock 11 to 12: the combs' values shifted right by 4 c + 1,
        rounded half up, into the output registers, which hold until the
        next sample. The shift is that of the code in `before`: the code
        of the last word offered."""
        last_code = self._before[:model.CODE_BITS]

        # The rounding behind the shift, on 17 bits: (v >> (s - 1)) + 1,
        # then one bit less, which is (v + 2^(s-1)) >> s.
        top = model.OUT_BITS + 1
        outs = []
        for value in (value_i, value_q):
            shifted = signed(top)
            rounded = signed(top + 1)
            self.comb += [
                Case(last_code, {c: shifted.eq(value[model.out_shift(c) - 1:
                                                     model.out_shift(c) - 1 + top])
                                 for c in range(model.CODE_MIN, model.CODE_MAX + 1)}),
                rounded.eq(shifted + 1),
            ]
            outs.append(rounded[1:top])

        # The sample's registers: the valid bit with a reset, the payload
        # without.
        source = self.source
        out_i, out_q = signed(model.OUT_BITS), signed(model.OUT_BITS)
        out_frame = Signal(reset_less=True)
        self.sync += [
            source.valid.eq(done),
            If(done,
                out_i.eq(outs[0]),
                out_q.eq(outs[1]),
                out_frame.eq(frame),
            ),
        ]
        self.comb += [
            source.i.eq(out_i),
            source.q.eq(out_q),
            source.frame.eq(out_frame),
        ]
