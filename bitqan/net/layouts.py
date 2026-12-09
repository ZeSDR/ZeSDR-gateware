#
# layouts.py: the shared path's own layouts and constants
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
# What the shared path's modules alone share, declared once (IF-001): plain
# data; word_number(), the path's one counter of a word's number; watch_of(), a
# word shown to a watching module; count_event_of(), the event of a counted
# outcome. What the Ethernet port, Linux's MAC and the slots take of the path
# is in frame.py, which this file builds on; no other block imports this one
# (WORK-002).

from math import ceil

from migen import If, Signal, bits_for
from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.counter_bank import event_description
from bitqan.net.frame import (LINUX_TX_FRAME_MAX, NET_CHECKSUM_BITS, NET_DATA_BITS,
                              NET_LENGTH_BITS, NET_SLOT_BITS, NET_WORD_SIZE, frame)

# A word's number in its frame: its bits, and the number it stops at.
NET_INDEX_BITS = 5
NET_INDEX_MAX = 2**NET_INDEX_BITS - 1

# Linux's transmit store: the power of two at or above the longest frame's
# words (2 256 for 9 022 bytes), and the frames that may wait in it.
NET_LINUX_TX_FRAME_WORDS = ceil(LINUX_TX_FRAME_MAX / NET_WORD_SIZE)
NET_LINUX_STORE_SIZE = 1 << (NET_LINUX_TX_FRAME_WORDS - 1).bit_length()
NET_LINUX_STORE_FRAMES = 16

# The wire's arbiter: bits of a burst setting, and the clocks it waits for
# a burst's next frame (ARCH-075).
NET_BURST_BITS = 8
NET_BURST_LINGER = 8

# `verdict` of a frame in Linux's transmit store: to the wire, to a slot,
# over Linux's limit, naming the range with no slot claiming it.
NET_VERDICT_WIRE = 0
NET_VERDICT_SLOT = 1
NET_VERDICT_OVER = 2
NET_VERDICT_UNCLAIMED = 3
NET_VERDICT_BITS = bits_for(NET_VERDICT_UNCLAIMED)

# The shared path's eight counts, by their words in its CounterBank, in the
# order of the outcomes: five of a frame from the wire, three of one from
# Linux. The two classifiers' events name a count by this number.
NET_COUNT_RX_ERRORS = 0
NET_COUNT_RX_FILTERED = 1
NET_COUNT_RX_LOCAL_DROPPED = 2
NET_COUNT_RX_OVERSIZE = 3
NET_COUNT_LINUX_RX_DROPPED = 4
NET_COUNT_LINUX_TX_DROPPED = 5
NET_COUNT_LINUX_TX_LOCAL_DROPPED = 6
NET_COUNT_LOCAL_TO_SLOTS = 7
NET_COUNTS = 8

# count_event: one event of the shared path's CounterBank, a count's
# number and an amount of 1 bit; a stream that never waits, from registers.
count_event = event_description(NET_COUNTS, 1)

# The facts of a frame, the parameters of `frame`: what a stage that has
# no use for them leaves out.
NET_FACTS = {name for name, *_ in frame.param_layout}

# watch: what a classifier gives the modules that watch a frame. It never
# waits; `index` is the word's number in its frame, stopping at 31.
watch = EndpointDescription(
    payload_layout=[
        ("data", NET_DATA_BITS),
        ("be", NET_WORD_SIZE),
        ("index", NET_INDEX_BITS),
    ])

# stored_record: a frame's record in Linux's transmit store, 62 bits: its
# bytes, its way, whether the DMA gave it up, its slot with verdict 1, and
# the two checksums to write: the header's, and the TCP or UDP one in
# lanes 0 and 1 (`packet_high` 0) or 2 and 3 of word `packet_word`.
stored_record = [
    ("length", NET_LENGTH_BITS),
    ("verdict", NET_VERDICT_BITS),
    ("bad", 1),
    ("slot", NET_SLOT_BITS),
    ("fill_header", 1),
    ("header_value", NET_CHECKSUM_BITS),
    ("fill_packet", 1),
    ("packet_word", NET_INDEX_BITS),
    ("packet_high", 1),
    ("packet_value", NET_CHECKSUM_BITS),
]

# stored: what the transmit store's queue holds, frame's payload with the
# record as its facts.
stored = EndpointDescription(payload_layout=frame.payload_layout, param_layout=stored_record)

# queued: `stored` as the store's queue keeps it, with `passes`, whether
# the frame passes the store's gate, derived from the record as it is
# written, so that the gate reads one bit of the record and derives
# nothing (ARCH-062).
queued = EndpointDescription(payload_layout=frame.payload_layout,
                             param_layout=stored_record + [("passes", 1)])


def word_number(module, endpoint):
    """A word's number in its frame, the one counter of the path: it counts
    the words taken at `endpoint`, goes back to 0 behind a frame's last
    word, and stops at NET_INDEX_MAX.

    module:   the module that holds the counter, a Migen Module.
    endpoint: the stream whose words are counted.
    Returns the register: the number of the word `endpoint` offers now,
    NET_INDEX_BITS wide."""
    number = Signal(NET_INDEX_BITS)
    module.sync += If(endpoint.valid & endpoint.ready,
        If(endpoint.last,
            number.eq(0),
        ).Elif(number != NET_INDEX_MAX,
            number.eq(number + 1),
        ),
    )
    return number


def watch_of(watch, word, index):
    """The statements that show a stage's word to a watching module, but
    for `valid`, which its classifier drives: a stage that may hold a word
    shows it once.

    watch: the module's `watch` endpoint. word: the stage's word.
    index: the register that holds the word's number.
    Returns a list of statements."""
    return [
        watch.last.eq(word.last),
        watch.data.eq(word.data),
        watch.be.eq(word.be),
        watch.index.eq(index),
    ]


def count_event_of(module, event, counted, count):
    """The event of a frame whose outcome is counted, in the clock after
    `counted` (LOSS-001): one word of `count_event` with `amount` 1, from
    registers.

    module:  the module that holds the registers, a Migen Module.
    event:   its `count_event` endpoint.
    counted: high in the clock that decides a counted outcome.
    count:   the outcome's count, a NET_COUNT_* value or expression.
    """
    valid = Signal()
    index = Signal(len(event.index), reset_less=True)
    module.sync += [
        valid.eq(counted),
        index.eq(count),
    ]
    module.comb += [
        event.valid.eq(valid),
        event.index.eq(index),
        event.amount.eq(1),
    ]
