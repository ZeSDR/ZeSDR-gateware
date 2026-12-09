#
# layouts.py: the streams, records and constants of Linux's MAC and DMA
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
# What the modules of Linux's MAC and DMA share, declared once (IF-001): plain
# data; descriptor_field(), an expression; and one_word(), the states of a run
# of one word with which both DMA halves hand a descriptor's word over. The
# frame `net.frame` and the record `station` are bitqan/net's; the memory
# streams `cmd`, `data` and `done`, and the burst rule (burst_words()), are the
# library's (bitqan/common/axi_bursts.py), which both DMA halves cut their runs
# with.
#
# A run of bytes is what a word read from memory gives of a frame: `count`
# bytes from lane `skip` on, byte lane n in bits 8 n upward. The bytes of
# a frame are its runs' bytes in order; `last` marks its last run, which
# may have no byte. A run with `error` taints its frame; a source that
# gives a frame up sends one more run with `last`, `error` and no byte.

from migen import If
from migen.genlib.fsm import NextState
from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.format import layout
from bitqan.gem import format as descriptors
from bitqan.net import frame as net

# The block's constants.
GEM_RX_JOIN_WAIT = 8192             # Clocks a frame of linux_local waits to be begun.
GEM_TX_BUFFERS_MAX = 64             # Buffers a frame of Linux's may have.
GEM_OWN_FCS_SIZE = 4                # A frame's own check sequence, bytes.
GEM_OWN_FCS_FRAME_MIN_SIZE = 64     # The least a frame with its own may have.
GEM_SEGMENT_HEADER_MIN_SIZE = 54    # A job's headers at least: Ethernet, IPv4, TCP.
GEM_SEGMENT_HEADER_MAX_SIZE = 128   # A job's headers at most: the header memory.

# The widths of the block's own fields.
GEM_SKIP_BITS = 2                   # A run's first lane.
GEM_COUNT_BITS = 3                  # A run's bytes, 0 to 4.
GEM_KIND_BITS = 2                   # A descriptor's segmentation type.
GEM_BUFFER_BITS = 14                # A buffer's bytes, as a descriptor holds them.
GEM_TOTAL_BITS = 20                 # A frame's or a job's bytes, all buffers.
GEM_ROOM_BITS = 15                  # A receive buffer's bytes for a frame.
GEM_OFFSET_BITS = 2                 # The receive buffer offset.
GEM_RING_BITS = 30                  # A ring's first descriptor, divided by 4.
GEM_POINTER_BITS = 32               # A descriptor's address.

# A descriptor of either ring, from its description (FMT-001): its bytes
# and its words, read as one run; the place of its control word, the word
# of its length, in words behind the address word. A run of one word.
GEM_DESCRIPTOR_SIZE = layout(descriptors.gem_rx_descriptor).header.size
GEM_DESCRIPTOR_WORDS = GEM_DESCRIPTOR_SIZE // net.NET_WORD_SIZE
GEM_CONTROL_WORD = {place.field.name: place.bit for place in
                    layout(descriptors.gem_rx_descriptor).header.places}["length"] // net.NET_DATA_BITS
GEM_ONE_WORD = 1

# The segmentation types a first descriptor names: a frame, a TCP job.
GEM_KIND_FRAME = 0
GEM_KIND_TCP = 2

# run: a run of bytes as it comes from memory, without facts.
run = EndpointDescription(payload_layout=[
    ("data", net.NET_DATA_BITS),
    ("skip", GEM_SKIP_BITS),
    ("count", GEM_COUNT_BITS),
    ("error", 1),
])

# pack_run: a Pack's sink, run's payload and the fact `fill` with the last
# run: Linux asks for the frame's checksums.
pack_run = EndpointDescription(payload_layout=run.payload_layout, param_layout=[("fill", 1)])

# packed: a Pack's source, net.frame's payload and its one fact `fill`.
packed = EndpointDescription(payload_layout=net.frame.payload_layout,
                             param_layout=[("fill", 1)])

# job: a frame's facts, one word per frame, offered before its first run
# (IF-003): the first descriptor's type, the first buffer's bytes (a
# job's headers), a job's payload bytes per segment, the bytes that follow
# in runs, and whether the frame wants its checksums written.
job = EndpointDescription(payload_layout=[
    ("kind", GEM_KIND_BITS),
    ("head", GEM_BUFFER_BITS),
    ("mss", GEM_BUFFER_BITS),
    ("total", GEM_TOTAL_BITS),
    ("fill", 1),
])

# The records, registered levels in sys (ARCH-030); a "pulse" field is
# high for one clock. The settings and commands of the two halves, from
# GemRegisters:
rx_control = [
    ("enable", 1),                  # Receive is enabled: NCR bit 2.
    ("room", GEM_ROOM_BITS),        # A buffer's bytes for a frame.
    ("offset", GEM_OFFSET_BITS),    # The bytes in front of a frame.
    ("checksum", 1),                # Receive checksum offload: NCFGR bit 24.
    ("ring", GEM_RING_BITS),        # The ring's first descriptor / 4.
    ("ring_set", 1),                # Pulse: RBQP was written.
]
tx_control = [
    ("enable", 1),                  # Transmit is enabled: NCR bit 3.
    ("start", 1),                   # Pulse: NCR bit 9.
    ("halt", 1),                    # Pulse: NCR bit 10.
    ("checksum", 1),                # Transmit checksum offload: DMACFG bit 11.
    ("ring", GEM_RING_BITS),        # The ring's first descriptor / 4.
    ("ring_set", 1),                # Pulse: TBQP was written.
]

# The two halves' state and events, to GemRegisters: the descriptor the
# next frame looks at (what RBQP and TBQP read), and pulses.
rx_status = [
    ("pointer", GEM_POINTER_BITS),
    ("received", 1),                # A frame is in Linux's memory.
    ("used", 1),                    # Its descriptor was used: dropped.
    ("too_long", 1),                # It was longer than the buffer.
    ("disabled", 1),                # Receive was disabled for it.
    ("fault", 1),                   # An error of the port.
]
tx_status = [
    ("pointer", GEM_POINTER_BITS),
    ("going", 1),                   # Level: TSR bit 3.
    ("sent", 1),                    # A frame was marked as sent.
    ("used", 1),                    # A first descriptor was used: the end.
    ("dropped", 1),                 # A frame was refused or not as found.
    ("fault", 1),                   # A frame was given up.
    ("bus_error", 1),               # Any error of the port.
]


def descriptor_field(word, description, name):
    """A field of a descriptor's word.

    word:        a 32-bit Migen value: the address word (bits 0 to 31 of
                 the descriptor) or the control word (bits 32 to 63).
    description: the descriptor's Format of format.py.
    name:        the field's name; it lies in one word.
    Returns the slice of `word` that holds the field. Raises KeyError for
    a name the format lacks, ValueError for a field across the words."""
    places = {p.field.name: p for p in layout(description).header.places}
    place = places[name]
    first = place.bit % net.NET_DATA_BITS
    if first + place.field.bits > net.NET_DATA_BITS:
        raise ValueError(f"{description.name}.{name} lies in two words")
    return word[first:first + place.field.bits]


# The three descriptions, by their role.
rx_descriptor = descriptors.gem_rx_descriptor
tx_descriptor = descriptors.gem_tx_descriptor
tx_descriptor_next = descriptors.gem_tx_descriptor_next


def one_word(fsm, name, write_cmd, write_data, address, word):
    """The states `name` and `name`_DATA of a run of one word to a port's
    writer, with which both halves hand a descriptor's word over: the
    command at `address`, then `word` with all strobes; then `name`_DONE,
    the answer, which the caller acts.

    fsm:        the half's FSM.
    name:       the first state's name.
    write_cmd:  the writer's AXI_CMD stream.
    write_data: the writer's AXI_WRITE_DATA stream.
    address:    the word's byte address; it does not move while the
                command is offered.
    word:       the 32-bit word written.
    """
    fsm.act(name,
        write_cmd.valid.eq(1),
        write_cmd.address.eq(address),
        write_cmd.words.eq(GEM_ONE_WORD),
        If(write_cmd.ready, NextState(name + "_DATA")),
    )
    fsm.act(name + "_DATA",
        write_data.valid.eq(1),
        write_data.data.eq(word),
        write_data.be.eq(net.NET_ALL_LANES),
        If(write_data.ready, NextState(name + "_DONE")),
    )
