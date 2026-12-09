#
# packets.py: spectrum datagrams built, taken apart and joined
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
# What is computed from the spectrum datagram's description (format.py;
# ARCH-081), on the library's Python reader, for the host's tools and the
# tests: a datagram from its fields and its bins, a datagram taken apart, a
# frame joined from its datagrams (Frames, the one join), and a frame's values
# in dB. A bin is carried as the element of the header's `width` says: all 16
# bits, or bits 15 to 8 of its value; the bins given and returned here are the
# values as carried.
#
# A datagram comes from outside, from any host: Frames refuses and counts
# every one that is no sound block of a frame (FMT-001: every bound from
# the description), and a refused one changes nothing.

import math

import numpy as np

from bitqan.common.format_reader import reader
from bitqan.spectrum_engine.format import SPECTRUM

# The format's reader, made once, and its constants.
SPECTRUM_READER = reader(SPECTRUM)
SPECTRUM_WIDTH = SPECTRUM_READER.values.width
SPECTRUM_SCALE = SPECTRUM_READER.values.scale
FFT_SIZE_MAX = SPECTRUM_READER.constants["fft_size_max"]
LOG2_STEPS = SPECTRUM_READER.constants["log2_steps"]

# dB of one step of the log2 scale at 16 bits: 10 log10(2) a log2.
DB_PER_STEP = 10 * math.log10(2) / LOG2_STEPS

# An 8-bit bin is bits 15 to 8 of its value: its weight.
NARROW_SHIFT = 8

# The frames in assembly at most: an older one still missing blocks is
# given up behind as many newer ones.
FRAMES_KEEP = 256

# The element of each width, by the width's value.
SPECTRUM_ELEMENTS = {
    SPECTRUM_WIDTH.bits16: SPECTRUM_READER.bin16,
    SPECTRUM_WIDTH.bits8: SPECTRUM_READER.bin8,
}


def _element(width):
    """The element's reader of a width; ValueError for a width that is
    neither 8 nor 16."""
    if width not in SPECTRUM_ELEMENTS:
        raise ValueError(f"spectrum: a width of {width} bits")
    return SPECTRUM_ELEMENTS[width]


def payload(bins, **fields):
    """A whole datagram.

    bins:   the bins as carried, in rising order; their number is the
            header's `block_size`.
    fields: the header's fields but `type` and `block_size`, by name;
            `width` is required, a field not given is 0.
    Returns the datagram's bytes. Raises ValueError for a width that is
    neither 8 nor 16 or a value out of its field's range, TypeError for a
    field the header lacks.
    """
    element = _element(fields.get("width"))
    header = SPECTRUM_READER.header.pack(type=SPECTRUM_READER.types["spectrum_block"],
                                         block_size=len(bins), **fields)
    return header + b"".join(element.pack(value=value) for value in bins)


def unpack(datagram):
    """A datagram taken apart.

    datagram: its bytes.
    Returns (the header's fields as a dict, the body's bins as a NumPy
    array), or None for less than a header, another type or a width that
    is neither 8 nor 16. The bins are those the body holds whole,
    `block_size` or not; the array, as the reader makes it, serves the
    host's tools at the board's rate.
    """
    fields = SPECTRUM_READER.header.unpack(datagram)
    if fields is None or fields["type"] != SPECTRUM_READER.types["spectrum_block"]:
        return None
    if fields["width"] not in SPECTRUM_ELEMENTS:
        return None
    values = SPECTRUM_ELEMENTS[fields["width"]].unpack_array(datagram, SPECTRUM_READER.header.size)
    return fields, values["value"]


def to_db(values, fields):
    """A frame's values in dB.

    values: the bins as carried.
    fields: the frame's header fields (`width`, `scale`, `shift`).
    Returns a NumPy array: on the log2 scale its steps' dB, on the linear
    one 20 log10 of the magnitude (a value of 0 taken as half a step).
    """
    v = np.asarray(values, dtype=float)
    narrow = fields["width"] == SPECTRUM_WIDTH.bits8
    if fields["scale"] == SPECTRUM_SCALE.log2:
        return v * 2.0**(NARROW_SHIFT if narrow else 0) * DB_PER_STEP
    shift = fields["shift"] + (NARROW_SHIFT if narrow else 0)
    return 20 * np.log10(np.maximum(v, 0.5) * 2.0**shift)


class Frames:
    """Datagrams in, whole frames out, by the one join of the format: a
    frame is the blocks of one `sample_counter` and `band`, block i's bins
    from bin `block_start` + i x `block_size` on. A frame still missing
    blocks when FRAMES_KEEP newer ones are in assembly is given up.

    A datagram that is no sound block of a frame is refused and counted
    in `refused`, and changes nothing: one unpack() refuses, one with
    fewer bins than `block_size` or a `block_size` of 0, a `block_count`
    of 0 or a `block_index` not below it, an `fft_size` beyond
    FFT_SIZE_MAX, bins beyond the spectrum's 2^`fft_size`, and one of
    another shape (`fft_size`, `block_start`, `block_size`,
    `block_count`) than its band's first frame in this join: a frame of
    another shape could not be joined with its band's others.
    """

    def __init__(self):
        """No frame in assembly yet, nothing refused."""
        self.parts = {}                 # (counter, band): {block index: bins}
        self.shapes = {}                # band: its first frame's shape
        self.refused = 0

    def add(self, datagram):
        """One datagram in.

        datagram: its bytes.
        Returns the frame it completes as (band, counter, fields, first
        bin, values: a NumPy array of the bins from the first on), else
        None: blocks still missing, or the datagram refused.
        """
        taken = self.block(datagram)
        if taken is None:
            return None
        fields, bins = taken

        # The block into its frame; the frame out once it is whole, its
        # blocks in their order from `block_start` on.
        key = (fields["sample_counter"], fields["band"])
        blocks = self.parts.setdefault(key, {})
        blocks[fields["block_index"]] = bins
        if len(blocks) < fields["block_count"]:
            if len(self.parts) > FRAMES_KEEP:
                del self.parts[next(iter(self.parts))]
            return None
        del self.parts[key]
        values = np.concatenate([blocks[i] for i in range(fields["block_count"])])
        return key[1], key[0], fields, fields["block_start"], values

    def block(self, datagram):
        """One datagram checked, as the class says.

        datagram: its bytes.
        Returns (its header's fields, its `block_size` bins), or None for
        a datagram refused, counted in `refused`.
        """
        # The header, and the bins it announces, as unpack() reads them.
        taken = unpack(datagram)
        if taken is None:
            return self._refuse()
        fields, bins = taken
        size, count = fields["block_size"], fields["block_count"]
        if not size or len(bins) < size or fields["block_index"] >= count:
            return self._refuse()

        # The spectrum's reach, and the band's shape.
        if fields["fft_size"] > FFT_SIZE_MAX or fields["block_start"] + count * size > 2**fields["fft_size"]:
            return self._refuse()
        shape = (fields["fft_size"], fields["block_start"], size, count)
        if self.shapes.setdefault(fields["band"], shape) != shape:
            return self._refuse()
        return fields, bins[:size]

    def _refuse(self):
        """A datagram refused: counted; None."""
        self.refused += 1
        return None


def spectrum(datagrams):
    """One spectrum, joined from its datagrams by the rule of Frames: block
    i's bins from bin `block_start` + i x `block_size` on, a datagram that
    Frames refuses left out.

    datagrams: the datagrams of one frame, in any order.
    Returns a list of the spectrum's 2^`fft_size` values in centred
    order, None where no datagram carried the bin (a block missing, the
    bins outside the blocks); None when no datagram is sound.
    """
    frames, out = Frames(), None
    for datagram in datagrams:
        taken = frames.block(datagram)
        if taken is None:
            continue
        fields, bins = taken
        out = out or [None] * 2**fields["fft_size"]
        first = fields["block_start"] + fields["block_index"] * fields["block_size"]
        out[first:first + len(bins)] = [int(v) for v in bins]
    return out
