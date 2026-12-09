#
# packets.py: what is computed from the format dmx: settings, order, packets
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
# Plain Python on the description in format.py (ARCH-081): the field `settings`
# of the four downmixers and back, a frame's order, the frames a payload holds,
# and a packet made and read. It is the reference of the framer, the settings
# and the sender in the tests, and the host tests' reader. A downmixer's
# setting is (channel, decimation): channel 0 RX1, 1 RX2; decimation 4, 8, 16
# or 32, 0 for off. It needs Python's standard library alone.

from bitqan.common.format_reader import reader
from bitqan.downmix.format import DMX
from bitqan.downmix.model import CODE_BITS, code

# The format's reader, its type and its constants (DMX_DOWNMIXERS and the
# others of dmx_format.h): one source of each number.
DMX_READER = reader(DMX)
DMX_TYPE = DMX_READER.types["dmx_frames"]
DOWNMIXERS = DMX_READER.constants["downmixers"]
FRAME_INSTANTS = DMX_READER.constants["frame_instants"]
SETTING_BITS = DMX_READER.constants["setting_bits"]
HEADER_SIZE = DMX_READER.header.size
SAMPLE_SIZE = DMX_READER.sample.size

# A downmixer's code within its four bits, and its channel above.
CODE_MASK = (1 << CODE_BITS) - 1
SETTING_MASK = (1 << SETTING_BITS) - 1


def settings(field_value):
    """The four downmixers' (channel, decimation) of a field `settings`,
    downmixer 0 first; decimation 0 for one that is off."""
    out = []
    for n in range(DOWNMIXERS):
        nibble = field_value >> SETTING_BITS * n & SETTING_MASK
        c = nibble & CODE_MASK
        out.append((nibble >> CODE_BITS, 1 << c if c else 0))
    return out


def field(setting_list):
    """The field `settings` of the downmixers' (channel, decimation),
    downmixer 0 first."""
    value = 0
    for n, (channel, decimation) in enumerate(setting_list):
        value |= (channel << CODE_BITS | code(decimation)) << SETTING_BITS * n
    return value


def _frame(setting_list):
    """(instant, downmixer) of each sample of a frame, in frame order: in
    each instant a multiple of a downmixer's decimation that downmixer's
    sample, the lowest downmixer first (REQ-DMX-002)."""
    return [(t, n) for t in range(FRAME_INSTANTS) for n, (_, d) in enumerate(setting_list)
            if d and t % d == 0]


def order(setting_list):
    """The downmixer of each sample of a frame, in order."""
    return [n for _, n in _frame(setting_list)]


def fit(max_payload, setting_list):
    """(frames, samples) of a packet for a slot's largest payload: as many
    whole frames as fit behind the header; (0, 0) when a frame has no
    sample or no frame fits (REQ-DMX-001)."""
    room = max(max_payload - HEADER_SIZE, 0) // SAMPLE_SIZE
    per_frame = len(_frame(setting_list))
    frames = room // per_frame if per_frame else 0
    return frames, frames * per_frame


def packet(counter, setting_list, frames):
    """A packet's bytes: its header for instant `counter` and the settings,
    then `frames`, a list of frames, each a list of (i, q) in frame
    order."""
    head = DMX_READER.header.pack(type=DMX_TYPE, frames=len(frames),
                                  settings=field(setting_list), counter=counter)
    return head + b"".join(DMX_READER.sample.pack(i=i, q=q) for frame in frames for i, q in frame)


def unpack(data):
    """A packet's header fields and each downmixer's samples: a dict of the
    header's fields, `settings` as the four (channel, decimation), and
    `streams`, per downmixer that is on a list of (instant, i, q). None for
    less than a header, another type, or a length that is not the header
    and its frames."""
    # The header, its type and its length.
    head = DMX_READER.header.unpack(data)
    if head is None or head["type"] != DMX_TYPE:
        return None
    setting_list = settings(head["settings"])
    frame = _frame(setting_list)
    if len(data) != HEADER_SIZE + head["frames"] * len(frame) * SAMPLE_SIZE:
        return None

    # Each sample to its downmixer, with its instant.
    streams = {n: [] for n, (_, d) in enumerate(setting_list) if d}
    at = HEADER_SIZE
    for f in range(head["frames"]):
        base = head["counter"] + f * FRAME_INSTANTS
        for t, n in frame:
            sample = DMX_READER.sample.unpack(data, at)
            streams[n].append((base + t, sample["i"], sample["q"]))
            at += SAMPLE_SIZE
    return dict(head, settings=setting_list, streams=streams)
