#
# dataport.py: the data port, its modules joined by rows 17 to 27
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
# The data port's block: its modules of one clock domain each, joined by the
# twelve crossings of rows 17 to 27 and 42, and
# the receive delay. The block has no logic of its own: a signal between two
# modules of one domain is connected as it is; one between two domains goes
# through one of the twelve (CDC-001, MOD-003), all of them here, in the
# block's top module (ARCH-080).
#
# The front end is LvdsPins (ARCH-132): behind its port_rx and port_tx
# every other module takes a word a clock of rfic. DataPort takes from it
# what is its own: the receive delay's width, the shift by which the clock
# meter's count is DATA_CLK's, and for the build the domain whose clock is
# DATA_CLK at its pin and the domains' periods. Its clocks, rfic_ddr and
# rfic, are one clock family inside it and add no row.
#
# Rows 26 and 42 are the pair's reset levels, sys's and the port's clock's
# each crossed once into the other (ResetLevels): every StreamCrossing of
# the pair takes them, row 21 here and the three users' through `resets`
# (CDC-004, ARCH-084).
#
# The modules of rfic are written for sys and renamed here. The setting
# latch of row 19 applies where an instant ends (Turn's port_word.whole),
# so the settings in force change all together between two instants and
# no instant sees two modes, two sources or half a test's length
# (REG-001). Its commit is the constant 1: every field is one word of
# its register, or taken only at a start (REG-003). After a reset of the
# domain it applies nothing until its crossing is valid (ARCH-079).
#
# Row 25 is LiteX's FreqMeter, whose crossing, a Gray-coded counter, the
# block declares as data at the meter's place, `data_clk` (ARCH-080):
# the walk for crossings outside the five shells passes over that place
# alone and covers the rest of the block.

from migen import Cat, ClockDomainsRenamer, Signal
from litex.gen import LiteXModule
from litex.soc.cores.freqmeter import FreqMeter

from bitqan.common.bit_crossing import BitCrossing
from bitqan.common.crossing_list import CrossingRow
from bitqan.common.event_counter import EventCounter
from bitqan.common.input_delay import InputDelay
from bitqan.common.pulse_crossing import PulseCrossing
from bitqan.common.reset_crossing import ResetCrossing
from bitqan.common.reset_levels import ResetLevels
from bitqan.common.setting_latch import SettingLatch
from bitqan.common.stream_crossing import StreamCrossing
from bitqan.common.time_base import TIME_BITS
from bitqan.common.value_crossing import ValueCrossing
from bitqan.rfic.alive import Alive
from bitqan.rfic.capture import Capture
from bitqan.rfic.capturestore import CaptureStore
from bitqan.rfic.checker import TestChecker
from bitqan.rfic.fbclock import FbClock
from bitqan.rfic.generator import TestGenerator
from bitqan.rfic.instants import Instants
from bitqan.rfic.layouts import (RFIC_CAPTURE_WORDS, RFIC_DOMAIN, capture, rfic_settle,
                                 rfic_slowest_clock_sys, settings)
from bitqan.rfic.lines import ControlLines
from bitqan.rfic.lvds import LvdsPins
from bitqan.rfic.mode import Mode
from bitqan.rfic.poweron import PowerOnHold, rfic_por_clocks
from bitqan.rfic.registers import Registers
from bitqan.rfic.testcontrol import TestControl
from bitqan.rfic.transmit import Transmit
from bitqan.rfic.turn import Turn

# Row 23's events, in the order of their counts.
RFIC_EVENTS = ("words", "errors", "frame_errors", "turn_slips")

# Row 25: FreqMeter's crossing, a Gray-coded counter of this width.
RFIC_FREQMETER_BITS = 6


class DataPort(LiteXModule):
    """The block: the AD936x's data pins as instants with their time, both
    ways; the chip's switches and its self-test.

    Parameters, the board's facts and sys's rate:
        pads:           the pad record ad9361_rfic, its data pins pairs.
        amp_en:         the pad TX_AMP_EN, or None on a board without a
                        transmit amplifier (ARCH-129).
        sys_clk_freq:   sys's frequency in Hz, for the clock meter's
                        second, the power-on hold's RFIC_POR_CLOCKS, the
                        test's stop time, the slowest clock's figure and
                        the settle time.
        delay_clk_freq: the delay reference's frequency in Hz.
        delay_group:    the delay group of the port's I/O bank.

    Streams:
        sample_rx (layouts.sample_rx, out, rfic): one word an instant; its
            `ready` is read by nothing.
        sample_tx (layouts.sample_tx, in, rfic): the IQ stream's instants;
            `ready` is the constant 1.

    Signals and records:
        mode (layouts.mode, out, sys): the status record.
        run (layouts.run, out, rfic): between runs, for the IQ stream's
            player; a register.
        band (layouts.band, in, rfic): from the spectrum engine.
        ps_lines (layouts.ps_lines, both ways, none): the PS's 17 lines.
        delay_ready (1, in, sys): the bank's delay reference is ready,
            crossed once by the top level (row 41).
        domain: the name of the port's clock domain, RFIC_DOMAIN.
        resets: the pair's ResetLevels (rows 26 and 42), which every
            StreamCrossing between sys and the port's clock takes.
        slowest_clock_sys: a clock of the slowest port in clocks of sys at
            sys_clk_freq (ARCH-029), which Alive, the slots and the IQ
            stream take, so that all follow the one rate.
        pin_domain, periods: for the build, the domain whose clock is
            DATA_CLK at its pin, and each of the front end's domains with
            its period in ns.

    Registers: the block rfic, the module `registers`, handed over in
    `register_blocks`. Clock domains: sys and rfic, joined by rows 17 to
    27 and 42; rfic_ddr inside the front end.
    """

    def __init__(self, pads, amp_en, sys_clk_freq, delay_clk_freq, delay_group):
        """Builds the block; the parameters are the class's."""
        rfic = ClockDomainsRenamer(RFIC_DOMAIN)
        self.domain = RFIC_DOMAIN
        self.slowest_clock_sys = slowest = rfic_slowest_clock_sys(sys_clk_freq)
        settle = rfic_settle(slowest)
        self.autocsr_exclude = {"registers", "data_clk"}

        # The front end, and the modules of rfic.
        self.pins = pins = LvdsPins(pads)
        self.pin_domain = pins.PIN_DOMAIN
        self.periods = pins.PERIODS
        self.turn = turn = rfic(Turn())
        self.instants = instants = rfic(Instants())
        self.transmit = transmit = rfic(Transmit())
        self.generator = generator = rfic(TestGenerator())
        self.checker = checker = rfic(TestChecker())
        self.capture = capture_ = rfic(Capture())
        self.fbclock = fbclock = rfic(FbClock())

        # The modules of sys, and the control lines, which have no clock.
        self.registers = registers = Registers(delay_clk_freq, sys_clk_freq)
        self.modes = modes = Mode(settle)
        self.alive = alive = Alive(slowest)
        self.test_control = control = TestControl(settle)
        self.capture_store = store = CaptureStore(settle)
        self.power_on = power_on = PowerOnHold(rfic_por_clocks(sys_clk_freq))
        self.lines = lines = ControlLines(pads, amp_en)

        # The interfaces to the other blocks.
        self.sample_rx = instants.sample_rx
        self.sample_tx = transmit.sample_tx
        self.mode = modes.mode
        self.run = instants.run
        self.band = lines.band
        self.ps_lines = lines.ps_lines
        self.delay_ready = Signal()
        self.register_blocks = {"rfic": registers}

        # Inside rfic: the cells' word to the turn, the marked samples to
        # their three users, the turn and the test words to the transmit
        # side, its word and the clock's gate to the cells.
        self.comb += [
            pins.port_rx.connect(turn.port_rx),
            turn.port_word.connect(instants.port_word),
            turn.port_word.connect(checker.port_word, omit={"ready"}),
            turn.port_word.connect(capture_.port_word, omit={"ready"}),
            transmit.turn.eq(turn.turn),
            generator.instant.eq(instants.sample_rx.valid),
            generator.test_tx.connect(transmit.test_tx, omit={"ready"}),
            transmit.port_tx.connect(pins.port_tx),
            pins.fb_run.eq(fbclock.run),
        ]

        # Inside sys: the registers to Mode, TestControl and CaptureStore,
        # and what they show.
        self.comb += [
            modes.enable_rx.eq(registers.enable_rx),
            modes.enable_tx.eq(registers.enable_tx),
            modes.enable_reset.eq(registers.enable_reset),
            modes.enable_port.eq(registers.enable_port),
            modes.one_channel.eq(registers.one_channel),
            modes.tx_amp.eq(registers.tx_amp),
            modes.alive.eq(alive.alive),
            modes.hold.eq(power_on.hold),
            control.run.eq(registers.run),
            control.length.eq(registers.length),
            control.alive.eq(alive.alive),
            store.capture.eq(registers.capture),
            store.capture_index.eq(registers.capture_index),
            store.alive.eq(alive.alive),
            registers.capture_word.eq(store.capture_word),
            registers.capture_taken.eq(store.taken),
            registers.done.eq(control.done),
            registers.time.eq(modes.mode.time),
        ]

        # The control pads: levels of sys, of the PS and of the spectrum
        # engine, no clock; the power-on hold among them (ARCH-095).
        self.comb += [
            lines.enable_rx.eq(registers.enable_rx),
            lines.enable_tx.eq(registers.enable_tx),
            lines.enable_reset.eq(registers.enable_reset),
            lines.hold.eq(power_on.hold),
            lines.amp.eq(modes.amp),
        ]

        # The receive delay: the front end's 7 lines, out and back, its taps
        # in sys, its reference's ready crossed by the top level (row 41).
        # The delay starts at tap 0; the radio server's tune sets it
        # (ARCH-086).
        self.delay = delay = InputDelay([pins.rx_lines[k] for k in range(pins.RX_LINES)],
                                        0, delay_clk_freq, delay_group)
        self.comb += [
            pins.rx_delayed.eq(Cat(*delay.delayed)),
            delay.value.eq(registers.rx_delay),
            delay.load.eq(registers.rx_delay_load),
            delay.ready.eq(self.delay_ready),
        ]

        self._crossings(pins, turn, instants, transmit, generator, checker, capture_, fbclock,
                        registers, modes, alive, control, store, lines)
        self._meter(pins, registers, sys_clk_freq)

    def _crossings(self, pins, turn, instants, transmit, generator, checker, capture_, fbclock,
                   registers, modes, alive, control, store, lines):
        """Rows 17 to 24, 26, 27 and 42: the crossings between the modules
        of the two domains. The parameters are the block's modules."""
        # Row 17: the domain's reset, on a global buffer (RST-001), with
        # the chip's (ARCH-024), the power-on hold's included
        # (ARCH-095). Row 18: RESETB as the PS drives it.
        self.reset_crossing = ResetCrossing(pins.cd_rfic, "sys")
        self.held_crossing = BitCrossing(None, "sys", i=lines.rst_n_ps)
        self.comb += [
            self.reset_crossing.reset.eq(modes.domain_reset),
            modes.rst_n.eq(self.held_crossing.o),
        ]

        # Row 19: the settings, one value, crossed once (CDC-004),
        # applied where an instant ends; its commit the constant 1.
        self.settings = latch = SettingLatch([(name, width, 0) for name, width in settings],
                                             "sys", RFIC_DOMAIN, with_commit=False)
        self.comb += [
            latch.i.rx.eq(modes.settings_rx),
            latch.i.tx.eq(modes.settings_tx),
            latch.i.single.eq(modes.settings_single),
            latch.i.rx2.eq(modes.settings_rx2),
            latch.i.tx_source.eq(registers.tx_source),
            latch.i.go.eq(control.go),
            latch.i.length.eq(control.length_out),
            latch.apply.eq(turn.port_word.whole),
        ]
        self.comb += [
            turn.single.eq(latch.o.single),
            turn.rx2.eq(latch.o.rx2),
            turn.rx.eq(latch.o.rx),
            turn.tx.eq(latch.o.tx),
            instants.rx.eq(latch.o.rx),
            instants.tx.eq(latch.o.tx),
            transmit.tx_source.eq(latch.o.tx_source),
            transmit.tx.eq(latch.o.tx),
            transmit.single.eq(latch.o.single),
            generator.tx_source.eq(latch.o.tx_source),
            checker.go.eq(latch.o.go),
            checker.length.eq(latch.o.length),
            fbclock.rx.eq(latch.o.rx),
            fbclock.tx.eq(latch.o.tx),
        ]

        # Rows 26 and 42: each domain's reset as a level in the other, once
        # for the pair (CDC-004): Alive takes the port's in sys, every
        # stream crossing of the pair both.
        self.resets = resets = ResetLevels("sys", RFIC_DOMAIN)
        self.comb += alive.in_reset.eq(resets.level["sys"])

        # Rows 20 and 21: a capture asked for, and its 16 words back.
        self.capture_start = PulseCrossing("sys", RFIC_DOMAIN)
        self.capture_words = StreamCrossing(capture, RFIC_DOMAIN, "sys", RFIC_CAPTURE_WORDS,
                                            resets)
        self.comb += [
            self.capture_start.i.eq(store.start),
            capture_.start.eq(self.capture_start.o),
            capture_.source.connect(self.capture_words.sink, omit={"ready"}),
            self.capture_words.source.connect(store.sink),
        ]

        # Row 22: the time; row 23: the four counts, the test's three
        # cleared by its start (ARCH-074); row 24: the test is done.
        self.time_crossing = ValueCrossing(TIME_BITS, RFIC_DOMAIN, "sys")
        self.counts = counts = EventCounter(RFIC_DOMAIN, events=len(RFIC_EVENTS))
        self.done_crossing = BitCrossing(RFIC_DOMAIN, "sys")
        self.comb += [
            self.time_crossing.i.eq(instants.time),
            modes.time_in.eq(self.time_crossing.o),
            counts.event.eq(Cat(checker.word, checker.error, checker.frame_error, turn.slip)),
            counts.clear.eq(Cat(control.clear, control.clear, control.clear, 0)),
            self.done_crossing.i.eq(checker.done),
            control.done_in.eq(self.done_crossing.o),
        ]
        self.comb += [getattr(registers, name).eq(count)
                      for name, count in zip(RFIC_EVENTS, counts.count)]

        # Row 27: the beat, for Alive.
        self.beat_crossing = BitCrossing(RFIC_DOMAIN, "sys")
        self.comb += [
            self.beat_crossing.i.eq(pins.beat),
            alive.beat.eq(self.beat_crossing.o),
        ]

    def _meter(self, pins, registers, sys_clk_freq):
        """Row 25: LiteX's FreqMeter counts the port's clock over a second
        of sys; its count, shifted to be DATA_CLK's, is rfic_data_clk_hz; its own register is left out of the
        block's collection. The meter stays on rfic, which is never faster
        than sys. The block declares its crossing at the meter's place.
        pins: the front end; registers: the register block; sys_clk_freq:
        sys's frequency in Hz."""
        self.data_clk = meter = FreqMeter(period=int(sys_clk_freq) - 1, clk=pins.cd_rfic.clk)
        self.upstream_crossings = [CrossingRow("value", RFIC_DOMAIN, "sys", RFIC_FREQMETER_BITS,
                                               where="data_clk", upstream="FreqMeter")]
        self.comb += registers.data_clk_hz.eq(meter.value.status << pins.DATA_CLK_SHIFT)
