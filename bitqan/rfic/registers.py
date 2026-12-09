#
# registers.py: the register block rfic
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
# The data port's Registers: the block's register block, which DataPort hands
# over as `register_blocks` under the name rfic. The registers stand in the
# order of RFIC_REGISTERS, without a gap; software takes each by its name from
# the build's files (SCOPE-003).
#
# LiteX's `n` counts registers, not bus words: a register wider than a
# word takes several words from its `n` on, and moves the words of every
# register behind it. rfic_time, 64 bits, is the one such register, so
# rfic_turn_slips has the `n` after it and the word after both of its
# words.
#
# The port's kind and its two directions are one set (ARCH-079,
# ARCH-056): rfic_one_channel and rfic_enable's rx and tx are written
# at any time and in any order, and bit 0 of the write strobe rfic_apply
# takes them, as they stand, into a SettingLatch, from whose committed
# set Mode and the control pads work. rfic_enable's reset bit is in force
# when it is written, and a write that sets it commits the set as well:
# the hold is one store, zesdr's from a signal handler, and the
# directions it writes, 0 in that store of 4, are those in force when the
# chip is released. The clocks of a commit: the bus writes rfic_apply in
# clock A, its strobe is high in A + 1, the set is committed in A + 2.
#
# rfic_clock_max_hz is a constant of the build (ARCH-029): a status
# register whose value is its reset value, as rfic_tap_fs, so that
# software reads it from the running board (ARCH-081).
#
# The module has no other logic: every output is a register's storage,
# the registered strobe of a write, or the latch's committed set
# (REG-002); what a value becomes on its way is Mode's, TestControl's
# and CaptureStore's.

from migen import Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRConstant, CSRField, CSRStatus, CSRStorage

from bitqan.common.event_counter import EVENT_COUNT_BITS
from bitqan.common.input_delay import INPUT_DELAY_TAP_BITS, INPUT_DELAY_TAPS, input_delay_tap_fs
from bitqan.common.raw_csr import RawCSR
from bitqan.common.setting_latch import SettingLatch
from bitqan.common.time_base import TIME_BITS
from bitqan.rfic.capturestore import RFIC_CAPTURE_INDEX_BITS
from bitqan.rfic.layouts import (RFIC_CAPTURE_WORDS, RFIC_CLOCK_MAX_HZ, RFIC_LVDS_LINES,
                                 RFIC_TEST_LENGTH_BITS, RFIC_TX_PRBS, RFIC_TX_SOURCE_BITS,
                                 RFIC_TX_STREAM, RFIC_TX_ZEROS, rfic_test_stop_ns)
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS

# The registers in their order, and each one's place in the block in
# LiteX's count (one a register).
RFIC_REGISTERS = ("tx_source", "rx_delay", "run", "length", "words", "errors", "done",
                  "data_clk_hz", "tap_fs", "capture", "capture_index", "capture_word",
                  "capture_taken", "frame_errors", "tx_amp", "enable", "one_channel", "time",
                  "turn_slips", "apply", "clock_max_hz")
RFIC_PLACES = {name: n for n, name in enumerate(RFIC_REGISTERS)}

# The set rfic_apply commits: name, width, reset value.
RFIC_APPLIED = (("rx", 1, 0), ("tx", 1, 0), ("one_channel", 3, 0))

# A count and every figure the block shows are a word, as an
# EventCounter's count; the tap's width and size are InputDelay's, the
# capture index's CaptureStore's.


class Registers(LiteXModule):
    """The block's registers.

    Parameters:
        delay_clk_freq: the delay reference's frequency in Hz, from which
            rfic_tap_fs is computed.
        sys_clk_freq: sys's rate in Hz, from which test_stop_ns is
            computed.

    Registers (the block rfic): tx_source, rx_delay, run, length, words,
        errors, done, data_clk_hz, tap_fs, capture (a strobe),
        capture_index, capture_word, capture_taken, frame_errors, tx_amp,
        enable, one_channel, time, turn_slips, apply (a strobe),
        clock_max_hz. Build constants: capture_words, idelay_taps,
        tx_zeros, tx_prbs, tx_stream, test_stop_ns.

    Signals, all in sys; out: registers' storage, registered strobes or
    the committed set:
        enable_rx, enable_tx (1 each, out): rfic_enable's directions as
            committed.
        enable_reset (1, out): rfic_enable's reset bit as written.
        enable_port (1, out): rfic_enable's port bit as written.
        one_channel (3, out): rfic_one_channel as committed.
        tx_amp (1, out), tx_source (2, out), run (1, out), length (32,
            out), rx_delay (5, out).
        rx_delay_load (1, out): high the clock after a write of rx_delay.
        capture (1, out): high the clock after a write of rfic_capture.
        capture_index (4, out).
        words, errors, frame_errors, turn_slips (32 each, in): row 23's
            counts.
        done (1, in), data_clk_hz (32, in), capture_word (26, in),
            capture_taken (1, in), time (64, in): what the registers show;
            data_clk_hz DATA_CLK's cycles.

    No stream. Clock domain: sys.
    """

    def __init__(self, delay_clk_freq, sys_clk_freq):
        """Builds the registers; the parameter is the class's."""
        p = RFIC_PLACES

        # The settings and the commands.
        self._tx_source = CSRStorage(RFIC_TX_SOURCE_BITS, n=p["tx_source"], name="tx_source",
            description="What the transmit pins carry: 0 zeros, 1 the test sequence, 2 sample_tx, 3 zeros.")
        self._rx_delay = CSRStorage(INPUT_DELAY_TAP_BITS, n=p["rx_delay"], name="rx_delay",
            description=f"The tap of the {RFIC_LVDS_LINES} receive delays, 0 to 31; loaded the clock after a write.")
        self._run = CSRStorage(1, n=p["run"], name="run",
            description="A test of the chip's sequence runs while set: it starts when set, stops when cleared.")
        self._length = CSRStorage(RFIC_TEST_LENGTH_BITS, n=p["length"], name="length",
            description="The test's words; 0: until rfic_run is cleared. Taken with the test's start.")
        self._capture = RawCSR(1, "capture", "A write of any value takes the next 16 samples of the port.",
                               "strobe", n=p["capture"])
        self._capture_index = CSRStorage(RFIC_CAPTURE_INDEX_BITS, n=p["capture_index"],
            name="capture_index", description="Which of the 16 captured samples rfic_capture_word shows.")
        self._tx_amp = CSRStorage(1, n=p["tx_amp"], name="tx_amp",
            description="The transmit amplifier's bias: TX_AMP_EN is high while set and transmit is on.")
        self._enable = CSRStorage(n=p["enable"], name="enable", fields=[
            CSRField("rx", description="Receive is on; committed by rfic_apply."),
            CSRField("tx", description="Transmit is on; committed by rfic_apply."),
            CSRField("reset", description="The chip is held in reset, at once; wins over rx and tx. "
                                          "A write that sets it commits as rfic_apply does."),
            CSRField("port", description="The port's clock domain, its serialisers among them, is held "
                                         "in reset while set, the chip left running; at once."),
        ], description="The chip's and the port's switches.")
        self._one_channel = CSRStorage(n=p["one_channel"], name="one_channel", fields=[
            CSRField("on", description="One channel each way (1R1T); 0: two (2R2T)."),
            CSRField("rx2", description="With one channel: receive is on RX2."),
            CSRField("tx2", description="With one channel: transmit is on TX2."),
        ], description="The channels' configuration; committed by rfic_apply, taken while both directions are off.")
        self._apply = RawCSR(1, "apply", "A write of bit 0 commits rfic_one_channel and rfic_enable's rx "
                             "and tx together.", "strobe", n=p["apply"])

        # What the block shows.
        self._words = CSRStatus(EVENT_COUNT_BITS, n=p["words"], name="words",
            description="The words compared in the test.")
        self._errors = CSRStatus(EVENT_COUNT_BITS, n=p["errors"], name="errors",
            description="The words of the test that differed.")
        self._done = CSRStatus(1, n=p["done"], name="done",
            description="rfic_length words were compared; 0 from the test's start.")
        self._data_clk_hz = CSRStatus(EVENT_COUNT_BITS, n=p["data_clk_hz"], name="data_clk_hz",
            description="The data clock's cycles in the last second.")
        self._tap_fs = CSRStatus(EVENT_COUNT_BITS, n=p["tap_fs"], name="tap_fs",
            reset=input_delay_tap_fs(delay_clk_freq),
            description="One tap of the receive delay, in femtoseconds: a constant.")
        self._capture_word = CSRStatus(n=p["capture_word"], name="capture_word", fields=[
            CSRField("q", RFIC_SAMPLE_BITS, description="The sample's Q, two's complement."),
            CSRField("i", RFIC_SAMPLE_BITS, description="The sample's I, two's complement."),
            CSRField("ch", description="The sample's channel: 0 RX1, 1 RX2."),
            CSRField("frame_bad", description="The sample's frame bits were wrong."),
        ], description="The captured sample at rfic_capture_index.")
        self._capture_taken = CSRStatus(1, n=p["capture_taken"], name="capture_taken",
            description="1 while the 16 samples of the capture the last write of rfic_capture "
                        "asked for are kept; 0 from a write until they are, and after a refused one.")
        self._frame_errors = CSRStatus(EVENT_COUNT_BITS, n=p["frame_errors"], name="frame_errors",
            description="The samples of the test whose frame bits were wrong.")
        self._time = CSRStatus(TIME_BITS, n=p["time"], name="time",
            description="The time base, 0 while both directions are off; lower word first.")
        self._turn_slips = CSRStatus(EVENT_COUNT_BITS, n=p["turn_slips"], name="turn_slips",
            description="The times the turn was held to come into step with the chip's frame "
                        "while a direction was on, after its first alignment in the run.")
        self._clock_max_hz = CSRStatus(EVENT_COUNT_BITS, n=p["clock_max_hz"], name="clock_max_hz",
            reset=RFIC_CLOCK_MAX_HZ,
            description="The fastest DATA_CLK the build is timed for, in Hz. A constant of the build.")

        # The build constants, under the names the C header gives them.
        self.capture_words = CSRConstant(RFIC_CAPTURE_WORDS, name="capture_words")
        self.idelay_taps = CSRConstant(INPUT_DELAY_TAPS, name="idelay_taps")
        self.tx_zeros = CSRConstant(RFIC_TX_ZEROS, name="tx_zeros")
        self.tx_prbs = CSRConstant(RFIC_TX_PRBS, name="tx_prbs")
        self.tx_stream = CSRConstant(RFIC_TX_STREAM, name="tx_stream")
        self.test_stop_ns = CSRConstant(rfic_test_stop_ns(sys_clk_freq), name="test_stop_ns")

        # The set of rfic_apply, committed by its bit 0, or by a write of
        # rfic_enable that sets the reset bit (ARCH-079).
        enable = self._enable.fields
        self.applied = latch = SettingLatch(RFIC_APPLIED, "sys", "sys", with_apply=False)
        self.comb += [
            latch.i.rx.eq(enable.rx),
            latch.i.tx.eq(enable.tx),
            latch.i.one_channel.eq(self._one_channel.storage),
            latch.commit.eq(self._apply.strobe[0] | (self._enable.re & enable.reset)),
        ]

        # The outputs: the committed set, the registers' storage and their
        # strobes.
        self.enable_rx, self.enable_tx = latch.o.rx, latch.o.tx
        self.one_channel = latch.o.one_channel
        self.enable_reset = enable.reset
        self.enable_port = enable.port
        self.tx_amp = self._tx_amp.storage
        self.tx_source = self._tx_source.storage
        self.run = self._run.storage
        self.length = self._length.storage
        self.rx_delay = self._rx_delay.storage
        self.rx_delay_load = self._rx_delay.re
        self.capture = self._capture.strobe
        self.capture_index = self._capture_index.storage

        # The inputs, into the statuses.
        self.words = Signal(EVENT_COUNT_BITS)
        self.errors = Signal(EVENT_COUNT_BITS)
        self.frame_errors = Signal(EVENT_COUNT_BITS)
        self.turn_slips = Signal(EVENT_COUNT_BITS)
        self.done = Signal()
        self.data_clk_hz = Signal(EVENT_COUNT_BITS)
        self.capture_word = Signal(len(self._capture_word.status))
        self.capture_taken = Signal()
        self.time = Signal(TIME_BITS)
        self.comb += [
            self._words.status.eq(self.words),
            self._errors.status.eq(self.errors),
            self._frame_errors.status.eq(self.frame_errors),
            self._turn_slips.status.eq(self.turn_slips),
            self._done.status.eq(self.done),
            self._data_clk_hz.status.eq(self.data_clk_hz),
            self._capture_taken.status.eq(self.capture_taken),
            self._time.status.eq(self.time),
        ]

        # The capture word by its fields, which make the status.
        for field in self._capture_word.fields.fields:
            self.comb += getattr(self._capture_word.fields, field.name).eq(
                self.capture_word[field.offset:field.offset + field.size])
