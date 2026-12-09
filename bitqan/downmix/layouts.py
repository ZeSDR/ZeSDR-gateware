#
# layouts.py: the downmixers' own stream layouts and records, declared once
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
# The block's own layouts (IF-001), every width from model.py, packets.py and
# the sample interface:
#
#   setting   record, 80 bits: the settings of all four and of a packet;
#             in sys as written (Settings' word), in rfic in force (the
#             latch's o)
#   instant   stream, never waits: Start to the four downmixers
#   phase     stream, never waits: a downmixer to its port of a table
#   wave      stream, never waits: a table to its downmixer, two clocks
#             after the phase
#   sample    stream, never waits, its payload holds: a downmixer to the
#             framer; the payload stays unchanged from a word to the same
#             downmixer's next, at least four clocks later
#   framing   record in rfic: Start to the framer
#   packet    stream of the "starting" kind: the framer to the sender,
#             through the crossing; the facts are valid with the first
#             word, which carries `begin`, and stay to the last
#
# A stream that never waits has no `ready` that anybody drives: its sink
# takes every word in the clock it is offered.

from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.time_base import TIME_BITS
from bitqan.downmix import model, packets
from bitqan.dsp import fixed
from bitqan.net.frame import NET_DATA_BITS, NET_SDR_PACKET_MAX
from bitqan.rfic.layouts import RFIC_SAMPLES

# The bits of an instant's time a downmixer reads: those below a frame,
# which hold every decimation's too.
DMX_T_BITS = (packets.FRAME_INSTANTS - 1).bit_length()

# The bits of a packet's frames and samples: the samples of the SDR's
# largest packet behind the header.
DMX_COUNT_BITS = ((NET_SDR_PACKET_MAX - packets.HEADER_SIZE) // packets.SAMPLE_SIZE).bit_length()

# The bits of the header's field `settings`: four bits a downmixer.
DMX_SETTINGS_BITS = packets.SETTING_BITS * packets.DOWNMIXERS

def mixer_name(name, n):
    """Downmixer n's field `name` (code, channel, k) as the record
    `setting` names it: the one place that numbers them."""
    return f"{name}{n}"


def mixer_field(record, name, n):
    """Downmixer n's field `name` of a record of layout `setting`."""
    return getattr(record, mixer_name(name, n))


# setting: per downmixer its code and its channel, so that the lowest 16
# bits are the header's field `settings` as it is; then the four k; then
# the frames and the samples of a packet.
setting = (
    [field for n in range(packets.DOWNMIXERS)
     for field in ((mixer_name("code", n), model.CODE_BITS), (mixer_name("channel", n), 1))]
    + [(mixer_name("k", n), model.PHASE_BITS) for n in range(packets.DOWNMIXERS)]
    + [("frames", DMX_COUNT_BITS), ("samples", DMX_COUNT_BITS)]
)

# instant: bits 4 to 0 of the instant's time, whether bits 9 to 0 are 0,
# whether every downmixer that takes it starts from rest, and both
# channels' samples.
instant = EndpointDescription([
    ("t", DMX_T_BITS), ("block", 1), ("rest", 1), *RFIC_SAMPLES,
])

# phase: the oscillator's phase to look up.
phase = EndpointDescription([("phase", model.PHASE_BITS)])

# wave: its cos and sin, two's complement, 17 fractional bits.
wave = EndpointDescription([("cos", fixed.COEF_BITS), ("sin", fixed.COEF_BITS)])

# sample: a decimated sample, and whether its instant begins a frame.
sample = EndpointDescription([("i", model.OUT_BITS), ("q", model.OUT_BITS), ("frame", 1)])

# framing: a packet may start; receive is on and the downmixers have
# started; the time of the newest instant offered that began a frame.
framing = [("go", 1), ("run", 1), ("time", TIME_BITS)]

# packet: a sample, I in bits 15 to 0 and Q above; the packet's first
# word; with its last word, that it was cut. Its facts: its frames, the
# settings of its samples as the header has them, the time of its first
# frame's first instant.
packet = EndpointDescription(
    [("data", NET_DATA_BITS), ("begin", 1), ("error", 1)],
    [("frames", DMX_COUNT_BITS), ("settings", DMX_SETTINGS_BITS), ("counter", TIME_BITS)],
)
