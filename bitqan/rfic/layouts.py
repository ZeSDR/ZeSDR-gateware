#
# layouts.py: the sample interface, the radio's records, the port's layouts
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
# Declared once (IF-001), for the block and its users. What other blocks
# import:
#
#   sample_rx, sample_tx   the sample interface (ARCH-020, -021)
#   mode                   the radio's mode in sys (ARCH-023, -029)
#   run                    between runs, in rfic, for the IQ stream's player
#   band                   the spectrum engine's band on CTRL_IN1 to 3
#   ps_lines, PS_LINES     the PS's 17 lines and their order
#   RFIC_DOMAIN            the name of the port's clock domain
#   RFIC_DDR_DOMAIN        the front end's second clock, DATA_CLK
#
# The sample interface is in the port's clock, rfic. Neither of its
# streams ever waits and neither has frames: `last` is not used. One word
# of sample_rx is one instant, the samples of both channels that belong to
# one count of the time base; consecutive words carry consecutive times,
# and in 2R2T two words are never in consecutive clocks. Every field is
# the word's own and is read with `valid`. sample_rx's `ready` is read by
# nothing: each user's sink drives its own with the constant 1, and System
# the data port's (ARCH-008); the sink of sample_tx drives it with the
# constant 1.
# A word of sample_tx offered one clock after the sample_rx word of instant
# T is instant T's transmit samples (ARCH-025).
#
# A record is a layout of levels, each a register's output (ARCH-030):
# mode in sys, band and run in rfic, ps_lines the PS's own.
#
# The block's own layouts: port_rx, port_word and port_tx have a word in
# every clock, their `valid` the constant 1 and their `ready` unused;
# capture's source does not look at `ready`; settings is the value of the
# port's SettingLatch, 41 bits; lvds_word is two cycles of DATA_CLK of the
# front end, a record between its two modules.

from fractions import Fraction
from math import ceil

from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.event_counter import EVENT_CROSSED_SOURCE_PERIODS, EVENT_CROSSED_SYS_PERIODS
from bitqan.common.time_base import TIME_BITS
from bitqan.common.value_crossing import (VALUE_CROSSING_LATE_PERIODS,
                                          VALUE_CROSSING_RECEIVER_PERIODS,
                                          VALUE_CROSSING_SENDER_PERIODS)
from bitqan.rfic.profiles import RFIC_BAND_BITS  # noqa: F401
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS

# The port's clock domain, whose name the three radio users take; the
# front end's second clock, DATA_CLK itself, of one clock family with it
# (ARCH-132).
RFIC_DOMAIN = "rfic"
RFIC_DDR_DOMAIN = "rfic_ddr"

# The fastest DATA_CLK the build is timed for, its rfic_clock_max_hz
# (ARCH-029): 250 MHz, above the chip's 245.76 MHz, with rfic at sys's 125
# MHz.
RFIC_CLOCK_MAX_HZ = 250_000_000

# The places of a clock's period in ns that the constraints write: to the
# picosecond.
RFIC_PERIOD_PLACES = 3

# Nanoseconds in a second.
RFIC_NS_PER_S = 10**9


def rfic_period_ns(hz, cycles=1):
    """The period in ns of `cycles` cycles of a clock of `hz` Hz, to the
    picosecond: a pin group's period, and a domain's for the build."""
    return round(cycles * RFIC_NS_PER_S / hz, RFIC_PERIOD_PLACES)

# The bits of one LVDS piece: a sample's 12 bits in two pieces on six
# lines, its most significant bits first (UG-570, figures 79 to 81).
RFIC_LVDS_PIECE_BITS = RFIC_SAMPLE_BITS // 2

# The words of a capture.
RFIC_CAPTURE_WORDS = 16

# Clocks FB_CLK runs on after both directions are off.
RFIC_FB_CLK_LINGER = 255

# Clocks of sys without a beat after which the port's clock counts as
# standing.
RFIC_ALIVE_TIMEOUT = 256

# Clocks of sys beyond RFIC_ALIVE_TIMEOUT by which `alive` falls after the
# port's clock's last edge: row 27's crossing, the timer's `done` and
# Alive's register.
RFIC_ALIVE_NOTICE = 5

# Clocks of the port kept at least between a run's closing word and the next
# run's first word.
RFIC_RUN_GAP = 20

# The step to which the settle time is rounded up.
RFIC_SETTLE_STEP = 256

# The slowest port clock is 2.083 MHz (ARCH-029), the chip's lowest sample
# rate, 25/12 MHz.
RFIC_SLOWEST_CLOCK_HZ = Fraction(25_000_000, 12)

# Clocks of the port by which a test's `done` follows its last word, so that
# the last counts reach sys before it: the checker's last event is in its count
# within EVENT_CROSSED_SOURCE_PERIODS of the port and EVENT_CROSSED_SYS_PERIODS
# of sys, a late first stage on either way included, and a period of sys is at
# most one of the port, as rfic is never faster than sys (ARCH-029).
RFIC_DONE_DELAY = EVENT_CROSSED_SOURCE_PERIODS + EVENT_CROSSED_SYS_PERIODS

# What the transmit pins carry, the values of the setting tx_source: zeros,
# the test sequence, sample_tx. A fourth value carries zeros too.
RFIC_TX_ZEROS = 0
RFIC_TX_PRBS = 1
RFIC_TX_STREAM = 2

# A mask's direction is on while its mask is not 0; the port is on while
# either is (ARCH-023).
def direction_on(rx, tx):
    """Whether receive or transmit is on, as gateware: `rx` and `tx` the
    two masks. Returns a Migen value of one bit."""
    return (rx != 0) | (tx != 0)


# The widths the layouts share: the channels of a mask (bit 0 the first
# channel, bit 1 the second), the transmit source and a test's length. The
# time's width is the library's TIME_BITS (TimeBase), the sample's the
# chip's RFIC_SAMPLE_BITS (sequence.py), the spectrum engine's band
# RFIC_BAND_BITS (profiles.py).
RFIC_CHANNELS = 2
RFIC_TX_SOURCE_BITS = 2
RFIC_TEST_LENGTH_BITS = 32

# A channel mask's values: the first channel, the second, both.
RFIC_CHANNEL_1 = 0b01
RFIC_CHANNEL_2 = 0b10
RFIC_BOTH_CHANNELS = 0b11

# Clocks of the port the settings of row 19 wait for their `apply`, the end
# of an instant: an instant's RFIC_CHANNELS clocks, and one more with a
# slip.
RFIC_APPLY_WAIT = RFIC_CHANNELS + 1

# Clocks of sys from a write of rfic_run's 0 to `go`'s fall at row 19's
# input: the register, then TestControl's `go`.
RFIC_TEST_GO_CLOCKS = 2

# The time a stopped test's last counts take to reach sys, at the slowest port
# clock (ARCH-029): `go` reaches row 19 (RFIC_TEST_GO_CLOCKS of sys), crosses
# into the port's clock within a round and the latency, a late first stage on
# either way included, and is applied at an instant's end; the checker's last
# event is in its count within row 23's EVENT_CROSSED_SOURCE_PERIODS and
# EVENT_CROSSED_SYS_PERIODS after that. RFIC_TEST_STOP_PORT clocks of the port
# and RFIC_TEST_STOP_SYS of sys; at the slowest clock rfic_test_stop_ns(), the
# register block's build constant `rfic_test_stop_ns`, which the radio server
# waits after a stop before it reads the counts. sys has one rate on every
# board (ARCH-004), so the figure is every board's (ARCH-126).
RFIC_TEST_STOP_PORT = (VALUE_CROSSING_RECEIVER_PERIODS + VALUE_CROSSING_LATE_PERIODS
                       + RFIC_APPLY_WAIT + EVENT_CROSSED_SOURCE_PERIODS)
RFIC_TEST_STOP_SYS = (RFIC_TEST_GO_CLOCKS
                      + VALUE_CROSSING_SENDER_PERIODS + VALUE_CROSSING_LATE_PERIODS
                      + EVENT_CROSSED_SYS_PERIODS)


def rfic_slowest_clock_sys(sys_clk_freq):
    """A clock of the slowest port in clocks of sys, rounded up (ARCH-029).

    sys_clk_freq: sys's rate in Hz, the one the data port is given
    (ARCH-004). Returns an int."""
    return ceil(sys_clk_freq / RFIC_SLOWEST_CLOCK_HZ)


def rfic_test_stop_ns(sys_clk_freq):
    """The time a stopped test's last counts take to reach sys, at the
    slowest port clock, in whole ns.

    sys_clk_freq: sys's rate in Hz, the one the data port is given
    (ARCH-004). Returns an int."""
    slowest = rfic_slowest_clock_sys(sys_clk_freq)
    return ceil(RFIC_NS_PER_S * (RFIC_TEST_STOP_PORT + Fraction(RFIC_TEST_STOP_SYS, slowest))
                / RFIC_SLOWEST_CLOCK_HZ)


def rfic_settle(slowest_clock_sys):
    """The clocks of sys after which a change has surely reached the port's
    clock and its effect has come back, at the slowest port clock
    (ARCH-029), for the waits of Mode, TestControl and CaptureStore: "off"
    reaches the port through row 19 and is taken at an instant's end, the
    closing word follows at the next and is offered, and the time's 0
    comes back through row 22, a late first stage on either way of each
    crossing included. The wait covers that way back with a standing clock
    noticed, a capture's words, and, as "off" may reach the port late and
    the next run's "on" at once, RFIC_RUN_GAP clocks of the port between
    two runs; the longest of the three, rounded up to a multiple of
    RFIC_SETTLE_STEP.

    slowest_clock_sys: a clock of the slowest port in clocks of sys, the
    data port's figure. Returns an int."""
    s = slowest_clock_sys
    late = VALUE_CROSSING_LATE_PERIODS

    # The closing word is made: "off" through row 19 (a round, the latency
    # and a late first stage, in clocks of the port and of sys), taken at
    # an instant's end, the word made at the next.
    closing = ((VALUE_CROSSING_RECEIVER_PERIODS + late + RFIC_APPLY_WAIT + RFIC_CHANNELS) * s
               + VALUE_CROSSING_SENDER_PERIODS + late)

    # The way back: the word offered and the time 0 an instant later, the
    # 0 through row 22 into sys; a standing clock noticed beyond it.
    back = (closing + (RFIC_CHANNELS + VALUE_CROSSING_SENDER_PERIODS + late) * s
            + VALUE_CROSSING_RECEIVER_PERIODS + late)
    noticed = back + RFIC_ALIVE_TIMEOUT + RFIC_ALIVE_NOTICE

    # Two runs apart: "off" late by the closing word and its own clock, and
    # the gap beyond it.
    apart = closing + s + RFIC_RUN_GAP * s

    # The longest of the three and a capture's words, rounded up.
    clocks = max(noticed, apart, RFIC_CAPTURE_WORDS * s)
    return ceil(clocks / RFIC_SETTLE_STEP) * RFIC_SETTLE_STEP

# The PS's EMIO GPIO lines 0 to 16 (Linux's 54 to 70), in their order:
# name, width, direction. Software holds the order by number, so the order
# is an interface; nothing else states it.
PS_LINE_OUT = "out"
PS_LINE_IN = "in"
PS_LINES = (
    ("rst_n", 1, PS_LINE_OUT),              # RESETB.
    ("enable", 1, PS_LINE_OUT),
    ("txnrx", 1, PS_LINE_OUT),
    ("en_agc", 1, PS_LINE_OUT),
    ("sync", 1, PS_LINE_OUT),
    ("ctrl", 4, PS_LINE_OUT),               # CTRL_IN0 to 3.
    ("stat", 8, PS_LINE_IN),                # CTRL_OUT0 to 7.
)

# Both channels' samples: I and Q of each, two's complement; declared
# here alone, and taken by every layout that carries an instant's samples
# (IF-001), with their names.
RFIC_SAMPLES = [
    ("i0", RFIC_SAMPLE_BITS), ("q0", RFIC_SAMPLE_BITS),
    ("i1", RFIC_SAMPLE_BITS), ("q1", RFIC_SAMPLE_BITS),
]
RFIC_SAMPLE_NAMES = tuple(name for name, _ in RFIC_SAMPLES)

# sample_rx, from the data port to its three users: an instant's number,
# the receive channels it carries (bit 0 RX1, bit 1 RX2; 0: receive is
# off), and their samples, 0 for a channel not in `rx`.
sample_rx = EndpointDescription([("time", TIME_BITS), ("rx", RFIC_CHANNELS)] + RFIC_SAMPLES)

# sample_tx, from the IQ stream to the data port: the transmit channels the
# word carries (bit 0 TX1, bit 1 TX2) and their samples, TX2's in i1 and q1
# in both kinds of port. The test generator's test_tx has this layout too.
sample_tx = EndpointDescription([("tx", RFIC_CHANNELS)] + RFIC_SAMPLES)

# mode, from the data port to the IQ stream, the spectrum engine and the
# downmixers, in sys: the two masks, the time base as sys sees it (0 while
# both directions are off and while the clock is not alive), and whether
# the port's clock runs and its domain is out of reset.
mode = [
    ("rx", RFIC_CHANNELS),
    ("tx", RFIC_CHANNELS),
    ("time", TIME_BITS),
    ("alive", 1),
]

# run, from the data port to the IQ stream, in rfic: `between`, the port
# is between runs, high in the clocks in which the time base reads 0 for
# no word of a run yet: from the clock after a run's closing word to the
# clock of the next run's first word, that word's clock included, and
# from the domain's reset on. It tells the player that the next word is a
# run's first, whose time is 0, without a read of sample_rx's time
# between words (ARCH-021, ARCH-025).
run = [("between", 1)]

# band, from the spectrum engine to the data port, in rfic: the band to put
# on CTRL_IN1 to 3 while `drive` is high.
band = [("drive", 1), ("band", RFIC_BAND_BITS)]

# ps_lines, from the board to the data port: `o` the lines from the PS,
# `i` the lines to it, each in PS_LINES' order from bit 0 up.
ps_lines = [
    ("o", sum(width for _, width, way in PS_LINES if way == PS_LINE_OUT)),
    ("i", sum(width for _, width, way in PS_LINES if way == PS_LINE_IN)),
]

# port_rx, from the front end to the turn: one channel's sample as the
# pins had it, RX_FRAME as it was with `i` and with `q` (in the word's
# first and its second cycle), and `split`: the front end gathered the
# word across a step of its phase, its pieces of two samples. port_tx,
# from the transmit side to the front end, is the same, `split` unused: it
# leaves as four pieces in two cycles.
port_rx = EndpointDescription([
    ("i", RFIC_SAMPLE_BITS), ("q", RFIC_SAMPLE_BITS),
    ("frame_i", 1), ("frame_q", 1), ("split", 1),
])
port_tx = port_rx

# lvds_pieces, inside the front end's gather: one cycle of DATA_CLK,
# the I piece taken on its falling edge and the Q piece on the rising edge
# after it, as the chip sends them, and RX_FRAME as it was with I.
lvds_pieces = [
    ("i", RFIC_LVDS_PIECE_BITS), ("q", RFIC_LVDS_PIECE_BITS), ("frame", 1),
]

# lvds_word, from the front end's cells to its gather: what the
# deserialisers give in a clock of rfic, two cycles of DATA_CLK, four
# samples of each of the seven receive lines (the six data lines, then
# RX_FRAME) in the order they were taken: t0 on a rising edge, t1 on the
# falling edge after it, t2 and t3 likewise.
RFIC_LVDS_LINES = RFIC_LVDS_PIECE_BITS + 1
RFIC_LVDS_WORD_PIECES = 4
lvds_word = [(f"t{n}", RFIC_LVDS_LINES) for n in range(RFIC_LVDS_WORD_PIECES)]

# port_word, from the turn to the instants, the test checker and the
# capture: the sample a clock later, its channel (0 RX1, 1 RX2), whether
# its frame bits were wrong, whether it opens an instant (two channels: it
# is kept for the instant) and whether it ends one. `opens` is the
# instant's `first`, which LiteX's endpoint reserves for itself.
port_word = EndpointDescription([
    ("i", RFIC_SAMPLE_BITS), ("q", RFIC_SAMPLE_BITS),
    ("ch", 1), ("frame_bad", 1), ("opens", 1), ("whole", 1),
])

# capture, from the capture to its store: a sample in the order of the
# fields of the register rfic_capture_word, from bit 0 up.
capture = EndpointDescription([
    ("q", RFIC_SAMPLE_BITS), ("i", RFIC_SAMPLE_BITS),
    ("ch", 1), ("frame_bad", 1),
])

# settings, what the port's clock is told: the mode's masks, the port's
# kind (ARCH-079), with one channel the configured receive channel, what
# the transmit pins carry, whether a test runs and its length in words.
settings = [
    ("rx", RFIC_CHANNELS),
    ("tx", RFIC_CHANNELS),
    ("single", 1),
    ("rx2", 1),
    ("tx_source", RFIC_TX_SOURCE_BITS),
    ("go", 1),
    ("length", RFIC_TEST_LENGTH_BITS),
]
