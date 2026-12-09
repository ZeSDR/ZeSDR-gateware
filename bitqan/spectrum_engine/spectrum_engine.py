#
# spectrum_engine.py: SpectrumEngine, the block's crossings and the joining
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
# The spectrum engine's top module (ARCH-080): its three crossings, the mend
# behind the stream's, and the joining of the modules, and no other logic. In
# the port's clock, given by its name: the stepper, the alignment, the chain
# (window, FFT, power, value) and Collect, each written for one clock and
# renamed. In sys: the banks, the streamer and the register block.
#
#   row 34  the ten settings, one set: a SettingLatch from sys to the
#           port's clock, committed by spectrum_engine_apply
#   row 35  the bins: a StreamCrossing from the port's clock to sys, on
#           the pair's reset levels that the data port gives
#           (ARCH-084), a word in every clock of the port, a FrameMend
#           behind it that ends a frame open when the port's clock stopped
#           or its domain was reset (`mode.alive`)
#   row 36  the band now: a ValueCrossing from the port's clock to sys, for
#           spectrum_engine_band
#
# The register block is handed over as `register_blocks` and is left out
# of this module's own collection of registers.

from migen import ClockDomainsRenamer, Record
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_mend import FrameMend
from bitqan.common.setting_latch import SettingLatch
from bitqan.common.stream_crossing import StreamCrossing
from bitqan.common.value_crossing import ValueCrossing
from bitqan.dsp.fft import FFT
from bitqan.dsp.power import Power
from bitqan.dsp.value import Value
from bitqan.dsp.window import Window
from bitqan.rfic import layouts as rfic
from bitqan.slots.layouts import slot_status, slot_status_rfic, slot_tx
from bitqan.spectrum_engine import layouts
from bitqan.spectrum_engine.align import Align
from bitqan.spectrum_engine.banks import Banks
from bitqan.spectrum_engine.collect import Collect
from bitqan.spectrum_engine.registers import Registers
from bitqan.spectrum_engine.stepper import Stepper
from bitqan.spectrum_engine.streamer import Streamer

# The bins' crossing: a word in every clock of the port, which its write side
# counts as held up to 6 places, within the 14 below which its `ready` stays
# high.
SPECTRUM_BINS_DEPTH = 16


class SpectrumEngine(LiteXModule):
    """The spectrum engine.

    Streams:  `sample_rx` (in, the port's clock): rfic sample_rx; `tx`
              (out, sys): the slot's tx, whole payloads to slot 3.
    Signals:  `band` (out, the port's clock): the record `band`; `mode`
              (in, sys): the record `mode`, `alive` alone used; `status`
              (in, sys): slot 3's status record; `status_rfic` (in, the
              port's clock, record slot_status_rfic): slot 3's `set`, the
              slots' crossed copy, a register of their crossing that goes
              to the stepper as it comes, no crossing of the block's
              (CDC-004, ARCH-030, ARCH-122).
    Registers: the block `spectrum_engine`, handed over as
              `register_blocks`.
    Clock domains: sys and the port's, `cd_rfic`.

    n:       the FFT's size as a power of two.
    cd_rfic: the name of the port's clock domain.
    resets:  the ResetLevels of sys and the port's clock, the data port's
             (rows 26 and 42), which row 35 takes.
    """

    def __init__(self, n, cd_rfic, resets):
        """Builds the block; the arguments are the class's."""
        self.sample_rx = stream.Endpoint(rfic.sample_rx)
        self.band = Record(rfic.band)
        self.mode = Record(rfic.mode)
        self.tx = stream.Endpoint(slot_tx)
        self.status = Record(slot_status)
        self.status_rfic = Record(slot_status_rfic)

        # The modules of the port's clock, renamed into it; those of sys.
        rename = ClockDomainsRenamer(cd_rfic)
        self.stepper = rename(Stepper(n))
        self.align = rename(Align(n))
        self.window = rename(Window(n))
        self.fft = rename(FFT(n))
        self.power = rename(Power(n))
        self.value = rename(Value(n))
        self.collect = rename(Collect(n))
        self.banks = Banks(n)
        self.streamer = Streamer(n)
        self.registers = registers = Registers(n)
        self.register_blocks = {"spectrum_engine": registers}
        self.autocsr_exclude = {"registers"}

        # The three crossings and the mend (ARCH-031).
        self.latch = SettingLatch(layouts.settings(n), "sys", cd_rfic, with_pending=True)
        self.bins = StreamCrossing(layouts.bins(n), cd_rfic, "sys", SPECTRUM_BINS_DEPTH, resets)
        self.mend = FrameMend(layouts.bins(n), may_hold=False)
        self.band_now = ValueCrossing(len(self.band.band), cd_rfic, "sys")

        # Row 34: the settings as written and their commit into the latch;
        # the set in force to the stepper, the value and Collect.
        latch = self.latch
        self.comb += latch.i.eq(registers.settings)
        self.comb += [
            latch.commit.eq(registers.commit),
            latch.apply.eq(self.stepper.apply),
            self.stepper.arrived_bands.eq(latch.arrived.bands),
            self.stepper.pending.eq(latch.pending),
            self.value.scale.eq(latch.o.scale),
            self.value.shift.eq(latch.o.shift),
        ]
        self.comb += self.stepper.settings.eq(latch.o)
        self.comb += self.collect.settings.eq(latch.o)

        # The port's clock: the samples and slot 3's crossed `set` to the
        # stepper (ARCH-122), the band to the data port and across row 36,
        # the frames along the chain.
        self.comb += [
            self.sample_rx.connect(self.stepper.sink),
            self.stepper.status_rfic.eq(self.status_rfic),
            self.band.eq(self.stepper.band),
            self.band_now.i.eq(self.stepper.band.band),
            registers.band.eq(self.band_now.o),
            self.stepper.source.connect(self.align.sink),
            self.align.run.eq(self.stepper.run),
            self.align.source.connect(self.window.sink),
            self.window.source.connect(self.fft.sink),
            self.fft.source.connect(self.power.sink),
            self.power.source.connect(self.value.sink),
            self.value.source.connect(self.collect.sink),
            self.align.slots.connect(self.collect.slots),
        ]

        # Row 35 and the mend into the banks; the banks, the streamer and
        # the slot in sys; the pulses to the counts.
        self.comb += [
            self.collect.source.connect(self.bins.sink),
            self.bins.source.connect(self.mend.sink),
            self.mend.alive.eq(self.mode.alive),
            self.mend.source.connect(self.banks.sink),
            self.banks.frame.connect(self.streamer.frame),
            self.streamer.read.connect(self.banks.read),
            self.banks.block.connect(self.streamer.block),
            self.streamer.source.connect(self.tx),
            self.streamer.status.eq(self.status),
            registers.sent.eq(self.streamer.sent),
            registers.unsent_pulse.eq(self.streamer.unsent),
            registers.skipped_pulse.eq(self.banks.skipped),
            registers.cut.eq(self.banks.cut),
            registers.lost_pulse.eq(self.banks.lost),
        ]
