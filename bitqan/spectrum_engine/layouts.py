#
# layouts.py: the spectrum engine's layouts and constants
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
# Every stream and record inside the block but the chain's, declared once
# (IF-001); the chain's are in bitqan/dsp/pipeline.py, and the record `band` is
# bitqan/rfic's. A layout that depends on the FFT's size is a function of n, N.
# The kinds:
#
#   samples     never waits; frames of M words, `last` on the last; the
#               facts valid with every word from the first. A frame that
#               cannot be completed ends early with one more word that
#               has `last` and `error` and no sample.
#   slot        never waits; no frames: one word a slot, its facts valid
#               with the word.
#   bins(n)     never waits; the library's "starting" kind: `begin` on
#               a frame's first word, the facts valid from it to the
#               frame's last; a frame that lost a word ends with `last`
#               and `error`; a frame that could not start is one word of
#               `begin`, `last` and `error` (Collect's FrameCut).
#   frame(n)    one word a spectrum, its sink holds it: offered from the
#               hand-over until the streamer has read all it wants.
#   read(n)     one word a run, its sink may hold it.
#   block       a run's bins, `last` on the last; its sink may hold any
#               word.
#   settings(n) the SettingLatch's layout: name, width, reset value.
#
# A run's first place is `start`: `first` is a name LiteX's endpoint keeps
# for itself.

from migen import bits_for
from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.payload_queue import PAYLOAD_LANES
from bitqan.common.time_base import TIME_BITS
from bitqan.dsp import fixed
from bitqan.rfic.layouts import RFIC_BAND_BITS
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS
from bitqan.spectrum_engine.format import SPECTRUM
from bitqan.spectrum_engine.packets import SPECTRUM_ELEMENTS, SPECTRUM_READER

# The bands: the chip's eight fast-lock profiles, named by the record
# `band`'s width.
SPECTRUM_BANDS = 2**RFIC_BAND_BITS

# The width of `bands`, which counts 0 to 8 and more.
SPECTRUM_BANDS_BITS = 4

# The width of a count of samples: a dwell, a delay, a scan wait.
SPECTRUM_SAMPLES_BITS = 32

# The widths the datagram's limits give: the linear scale's shift, the
# register's and the datapath's, and a spectrum's datagrams (ARCH-081: a
# number has one source). The shift's is the register block's name: the
# format's SPECTRUM_SHIFT_BITS is the header field's, another width.
_CONSTANTS = SPECTRUM.constant_values()
SPECTRUM_ENGINE_SHIFT_BITS = bits_for(_CONSTANTS["shift_max"])
SPECTRUM_BLOCK_COUNT_BITS = bits_for(_CONSTANTS["block_count_max"])
# The datagrams' number, as wide as the header's field `sequence`.
SPECTRUM_SEQUENCE_BITS = next(f.bits for f in SPECTRUM.fields if f.name == "sequence")

# The width of `bin_bytes`, the bytes of a bin: 1, 2, or 0 for a width
# that is neither 8 nor 16; and its value after a reset, from `width`'s 16.
SPECTRUM_BIN_BYTES_BITS = 2
SPECTRUM_BIN_BYTES_RESET = 2

# Positions of the grid the stepper decides before the first dwell.
SPECTRUM_LEAD = 4

# The payload queue's payloads; its words are queue_size(n), a whole number of
# grains: half a block RAM tile, 512 words of up to 36 bits (RES-001).
SPECTRUM_QUEUE_PAYLOADS = 16
SPECTRUM_QUEUE_GRAIN = 512


def queue_size(n):
    """The payload queue's words: a whole spectrum, so that the bank is
    free once its last datagram is in. The
    largest whole spectrum in the queue's SPECTRUM_QUEUE_PAYLOADS datagrams
    has M bins of the widest element, M / SPECTRUM_QUEUE_PAYLOADS a
    datagram behind its header; the depth is its words rounded up to a
    whole number of SPECTRUM_QUEUE_GRAIN (RES-001). A
    longest datagram, a block of M bins, fits too.

    n: the FFT's size as a power of two.
    Returns the words, a multiple of SPECTRUM_QUEUE_GRAIN.
    """
    # One datagram of the spectrum, in words of the queue; then all of
    # them, to the grain above.
    widest = max(element.size for element in SPECTRUM_ELEMENTS.values())
    datagram = SPECTRUM_READER.header.size + 2**n // SPECTRUM_QUEUE_PAYLOADS * widest
    words = SPECTRUM_QUEUE_PAYLOADS * -(-datagram // PAYLOAD_LANES)
    return -(-words // SPECTRUM_QUEUE_GRAIN) * SPECTRUM_QUEUE_GRAIN


def _facts(n):
    """The facts of a spectrum, 84 + 2 (n + 1) bits: its frame's `time` and
    `band`, and the scan's scale, shift and block settings."""
    return [
        ("time", TIME_BITS),
        ("band", RFIC_BAND_BITS),
        ("scale", 1),
        ("shift", SPECTRUM_ENGINE_SHIFT_BITS),
        ("block_start", n + 1),
        ("block_size", n + 1),
        ("block_count", SPECTRUM_BLOCK_COUNT_BITS),
        ("bin_bytes", SPECTRUM_BIN_BYTES_BITS),
    ]


def bins(n):
    """The bins of a spectrum, from Collect to Banks: `value`, `begin`
    and `error`; the spectrum's facts."""
    return EndpointDescription([("value", fixed.VALUE_BITS), ("begin", 1), ("error", 1)],
                               _facts(n))


def frame(n):
    """A spectrum handed over: no payload; the spectrum's facts."""
    return EndpointDescription([], _facts(n))


def read(n):
    """A run of bins to read from a bank: `start`, its first place, n
    bits, and `count`, its bins, n + 1 bits."""
    return EndpointDescription([("start", n), ("count", n + 1)])


def settings(n):
    """The ten settings, one set (ARCH-078): name, width and the
    reset value of its register, 117 + 2 (n + 1) bits."""
    return [
        ("bands", SPECTRUM_BANDS_BITS, 0),
        ("dwell", SPECTRUM_SAMPLES_BITS, 0),
        ("delay", SPECTRUM_SAMPLES_BITS, 0),
        ("scan_wait", SPECTRUM_SAMPLES_BITS, 0),
        ("scale", 1, 0),
        ("shift", SPECTRUM_ENGINE_SHIFT_BITS, 0),
        ("block_start", n + 1, 0),
        ("block_size", n + 1, 0),
        ("block_count", SPECTRUM_BLOCK_COUNT_BITS, 0),
        ("bin_bytes", SPECTRUM_BIN_BYTES_BITS, SPECTRUM_BIN_BYTES_RESET),
    ]


# The stepper's frames of samples: `i`, `q` (signed) and `error`; the
# facts `time` and `band`.
samples = EndpointDescription(
    [("i", (RFIC_SAMPLE_BITS, True)), ("q", (RFIC_SAMPLE_BITS, True)), ("error", 1)],
    [("time", TIME_BITS), ("band", RFIC_BAND_BITS)])

# One word a slot of the grid: whether it carried a whole frame, and that
# frame's facts.
slot = EndpointDescription([("real", 1)], [("time", TIME_BITS), ("band", RFIC_BAND_BITS)])

# A run's bins, read from a bank.
block = EndpointDescription([("value", fixed.VALUE_BITS)])
