#
# registers.py: Registers, the block spectrum_engine and its counters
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
# The register block `spectrum_engine`, at its places: the settings and
# statuses at 0 to 13, then `unsent`, the commit register
# `spectrum_engine_apply`, `lost`, without a gap (SCOPE-003). The ten settings,
# places 0 to 9, are one set (REG-003, ARCH-078): they are written at any time
# and read back as written; a write of 1 to bit 0 of `spectrum_engine_apply`
# gives one clock of `commit`, the registered pulse the SettingLatch takes the
# set with (REG-002). `bin_bytes` is derived here, once, from `width`
# (REG-001). Four EventCounters in sys keep the counts (ARCH-074: fewer than
# eight).

from migen import Case, Cat, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRStatus, CSRStorage

from bitqan.common.event_counter import EVENT_COUNT_BITS, EventCounter
from bitqan.common.raw_csr import RawCSR
from bitqan.rfic.layouts import RFIC_BAND_BITS
from bitqan.spectrum_engine import layouts

# The places of the registers, n, in bus words.
REGISTERS_BANDS = 0
REGISTERS_DWELL = 1
REGISTERS_DELAY = 2
REGISTERS_SCAN_WAIT = 3
REGISTERS_BLOCK_START = 4
REGISTERS_BLOCK_SIZE = 5
REGISTERS_BLOCK_COUNT = 6
REGISTERS_WIDTH = 7
REGISTERS_SCALE = 8
REGISTERS_SHIFT = 9
REGISTERS_FFT_SIZE = 10
REGISTERS_FRAMES = 11
REGISTERS_SKIPPED = 12
REGISTERS_BAND = 13
REGISTERS_UNSENT = 14
REGISTERS_APPLY = 15
REGISTERS_LOST = 16

# `width`'s bits, its value after a reset, and what each width gives
# `bin_bytes`; any other width gives 0.
REGISTERS_WIDTH_BITS = 8
REGISTERS_WIDTH_RESET = 16
REGISTERS_BIN_BYTES = {8: 1, 16: 2}

# The bits of `fft_size`; `unsent`'s two pulses: a cut and an unsent in one
# clock count two.
REGISTERS_FFT_SIZE_BITS = 8
REGISTERS_UNSENT_PULSES = (2,)


class Registers(LiteXModule):
    """The block `spectrum_engine`.

    Registers: seventeen, at the places REGISTERS_*.
    Signals:   `settings` (out): the ten settings as written, the
               SettingLatch's `i`, `bin_bytes` derived from `width`;
               `commit` (out): one clock high for each write of bit 0 of
               `spectrum_engine_apply`, a register; `band` (in): the band
               now, from the crossing of row 36; `sent`, `skipped_pulse`,
               `cut`, `unsent_pulse`, `lost_pulse` (in): the pulses of
               Banks and Streamer, counted into frames, skipped, unsent
               and lost.
    Clock domains: one, `sys`.

    n: the FFT's size as a power of two.
    """

    def __init__(self, n):
        """Builds the block; the argument is the class's."""
        self.settings = Record([(name, width) for name, width, _ in layouts.settings(n)])
        self.band = Signal(RFIC_BAND_BITS)
        self.sent = Signal()
        self.skipped_pulse = Signal()
        self.cut = Signal()
        self.unsent_pulse = Signal()
        self.lost_pulse = Signal()

        # The ten settings, read back as written.
        self.bands = CSRStorage(layouts.SPECTRUM_BANDS_BITS, n=REGISTERS_BANDS,
            description="Bands scanned, 1 to 8 (more counts as 8); 0: none.")
        self.dwell = CSRStorage(layouts.SPECTRUM_SAMPLES_BITS, n=REGISTERS_DWELL,
            description="Samples per band; 0 counts as 1.")
        self.delay = CSRStorage(layouts.SPECTRUM_SAMPLES_BITS, n=REGISTERS_DELAY,
            description="Samples left out at each dwell's start.")
        self.scan_wait = CSRStorage(layouts.SPECTRUM_SAMPLES_BITS, n=REGISTERS_SCAN_WAIT,
            description="Samples between two scans; 0: none.")
        self.block_start = CSRStorage(n + 1, n=REGISTERS_BLOCK_START,
            description="The first block's first bin.")
        self.block_size = CSRStorage(n + 1, n=REGISTERS_BLOCK_SIZE,
            description="Bins per block.")
        self.block_count = CSRStorage(layouts.SPECTRUM_BLOCK_COUNT_BITS, n=REGISTERS_BLOCK_COUNT,
            description="Datagrams per spectrum.")
        self.width = CSRStorage(REGISTERS_WIDTH_BITS, reset=REGISTERS_WIDTH_RESET,
            n=REGISTERS_WIDTH, description="Bits per bin: 8 or 16.")
        self.scale = CSRStorage(1, n=REGISTERS_SCALE,
            description="0: log2 in 1/1024; 1: linear.")
        self.shift = CSRStorage(layouts.SPECTRUM_ENGINE_SHIFT_BITS, n=REGISTERS_SHIFT,
            description="The linear scale's right shift.")

        # What the block shows: N, the three counts, the band now; the
        # fourth count after the commit register, at the next free place.
        self.fft_size = CSRStatus(REGISTERS_FFT_SIZE_BITS, reset=n, n=REGISTERS_FFT_SIZE,
            description="N: the FFT has 2^N points.")
        self.frames = CSRStatus(EVENT_COUNT_BITS, n=REGISTERS_FRAMES,
            description="Spectra sent whole: all their datagrams in the payload queue.")
        self.skipped = CSRStatus(EVENT_COUNT_BITS, n=REGISTERS_SKIPPED,
            description="Spectra skipped: the bank before was not read yet.")
        self.band_now = CSRStatus(RFIC_BAND_BITS, name="band", n=REGISTERS_BAND,
            description="The band the engine is at, or was at when it stopped.")
        self.unsent = CSRStatus(EVENT_COUNT_BITS, n=REGISTERS_UNSENT,
            description="Spectra computed and not sent whole.")

        # The commit register, and the fourth count.
        self.apply = RawCSR(1, "apply", "Write 1: the ten settings as they stand are the set "
                            "to apply, at the next scan's start; a bands of 0 at once.",
                            "strobe", n=REGISTERS_APPLY)
        self.lost = CSRStatus(EVENT_COUNT_BITS, n=REGISTERS_LOST,
            description="Spectra that could not start: their first bin found Collect's "
                        "FrameCut still holding the closing word of the spectrum before.")
        self.commit = self.apply.strobe[0]

        # The settings as written, each a register's storage; `bin_bytes`,
        # which no register holds, derived once into a register.
        settings = self.settings
        self.comb += [
            settings.bands.eq(self.bands.storage),
            settings.dwell.eq(self.dwell.storage),
            settings.delay.eq(self.delay.storage),
            settings.scan_wait.eq(self.scan_wait.storage),
            settings.block_start.eq(self.block_start.storage),
            settings.block_size.eq(self.block_size.storage),
            settings.block_count.eq(self.block_count.storage),
            settings.scale.eq(self.scale.storage),
            settings.shift.eq(self.shift.storage),
        ]
        bin_bytes = Signal(layouts.SPECTRUM_BIN_BYTES_BITS, reset=layouts.SPECTRUM_BIN_BYTES_RESET)
        self.sync += Case(self.width.storage, {
            **{width: bin_bytes.eq(count) for width, count in REGISTERS_BIN_BYTES.items()},
            "default": bin_bytes.eq(0),
        })
        self.comb += [self.settings.bin_bytes.eq(bin_bytes), self.band_now.status.eq(self.band)]

        # The four counts.
        self.count_frames = EventCounter()
        self.count_skipped = EventCounter()
        self.count_unsent = EventCounter(events=REGISTERS_UNSENT_PULSES)
        self.count_lost = EventCounter()
        self.comb += [
            self.count_frames.event.eq(self.sent),
            self.count_skipped.event.eq(self.skipped_pulse),
            self.count_unsent.event.eq(Cat(self.cut, self.unsent_pulse)),
            self.frames.status.eq(self.count_frames.count[0]),
            self.skipped.status.eq(self.count_skipped.count[0]),
            self.unsent.status.eq(self.count_unsent.count[0]),
            self.count_lost.event.eq(self.lost_pulse),
            self.lost.status.eq(self.count_lost.count[0]),
        ]
