#
# collect.py: Collect, the whole frames' bins with their facts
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
# The end of the chain: of the values the chain gives, a position each, the
# bins of the real slots go to the bins' crossing, each frame as the
# library's "starting" kind: `begin` on its first word, its facts from that
# word to its last. A slot's word of `slots` comes in the clock after the
# slot's last position was decided and its first bin L + 3 clocks after; the
# next slot's word M clocks after this one's: so one kept set of facts holds
# between the two, which needs L + 4 below M, checked when the module is built.
#
# The crossing's sink is ready in every clock outside a reset; Collect
# cannot hold a bin, and hands its bins to the library's FrameCut, whose
# one rule decides what cannot be sent (ARCH-008). A bin that FrameCut
# cannot take cuts its frame: the rest is not offered, and FrameCut's
# closing word, `last` and `error`, counts the frame in
# `spectrum_engine_unsent`. A real frame whose first bin FrameCut cannot
# take, the closing word still owed, does not start: FrameCut's word of
# `begin`, `last` and `error` stands for it, and Banks counts it in
# `spectrum_engine_lost` (LOSS-001). No clock is counted.

from migen import If, Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_cut import FrameCut
from bitqan.common.time_base import TIME_BITS
from bitqan.dsp import pipeline
from bitqan.dsp.fft import fft_latency
from bitqan.dsp.power import POWER_LATENCY
from bitqan.dsp.value import VALUE_LATENCY
from bitqan.dsp.window import WINDOW_LATENCY
from bitqan.rfic.layouts import RFIC_BAND_BITS
from bitqan.spectrum_engine import layouts

# The settings a spectrum takes as its facts.
COLLECT_SETTINGS = ("scale", "shift", "block_start", "block_size", "block_count", "bin_bytes")

# The clocks between a slot's word and its first bin beyond the chain's
# latency, and Collect's own: L + 4 must be below M.
COLLECT_MARGIN = 4


def chain_latency(n):
    """L, the chain's latency at 2^n points: the window's, the FFT's, the
    power's and the value's, each its stage's constant."""
    return WINDOW_LATENCY + fft_latency(n) + POWER_LATENCY + VALUE_LATENCY


class Collect(LiteXModule):
    """The real slots' bins, with their facts, to the bins' crossing.

    Streams:  `sink`, dsp.value(n): the chain's values, never waits;
              `slots`, spectrum_engine.slot: from Align; `source`,
              spectrum_engine.bins(n): the bins of the real slots, to the
              crossing's sink, a clock after their values: FrameCut's
              register.
    Signals:  `settings` (in): the six settings of COLLECT_SETTINGS, the
              SettingLatch's `o`, a spectrum's facts as they stand.
    Registers: none of the bus.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two. Raises ValueError where L + 4 is
       not below M.
    """

    def __init__(self, n):
        """Builds the module; the argument is the class's."""
        size = 2**n
        if chain_latency(n) + COLLECT_MARGIN >= size:
            raise ValueError(f"Collect: a chain of {chain_latency(n)} clocks at 2^{n} points")
        self.sink = sink = stream.Endpoint(pipeline.value(n))
        self.slots = slots = stream.Endpoint(layouts.slot)
        self.frame_cut = fc = FrameCut(layouts.bins(n))
        self.source = fc.source
        offer = fc.sink
        self.settings = Record([(name, width) for name, width, _ in layouts.settings(n)
                                if name in COLLECT_SETTINGS])
        self.comb += [sink.ready.eq(1), slots.ready.eq(1)]

        # The six facts of the settings, as they stand: they change only
        # when the chain is empty.
        self.comb += offer.param.eq(self.settings)

        # 1. A slot's word kept: whether it was real, and its facts.
        held = Signal()
        emitting = Signal()
        kept_time = Signal(TIME_BITS, reset_less=True)
        kept_band = Signal(RFIC_BAND_BITS, reset_less=True)
        self.sync += If(slots.valid, kept_time.eq(slots.time), kept_band.eq(slots.band))

        # 2. A slot's first bin takes what its word said: `emitting` and
        # the frame's facts, which stand to its last word; FrameCut's cut
        # ends the frame here too. A slot's word sets `held` for its slot.
        first = sink.valid & (sink.pos == 0)
        frame_time = Signal(TIME_BITS, reset_less=True)
        frame_band = Signal(RFIC_BAND_BITS, reset_less=True)
        self.sync += [
            If(first,
                emitting.eq(held),
                held.eq(0),
                frame_time.eq(kept_time),
                frame_band.eq(kept_band),
            ),
            If(slots.valid, held.eq(slots.real)),
            If(fc.cut, emitting.eq(0)),
        ]

        # 3. A value handed to FrameCut if it belongs to a real slot, with
        # `begin` on the first bin and `last` on the last.
        self.comb += [
            offer.valid.eq(sink.valid & Mux(sink.pos == 0, held, emitting)),
            offer.value.eq(sink.value),
            offer.begin.eq(sink.pos == 0),
            offer.last.eq(sink.pos == size - 1),
            offer.error.eq(0),
            offer.time.eq(Mux(first, kept_time, frame_time)),
            offer.band.eq(Mux(first, kept_band, frame_band)),
        ]
