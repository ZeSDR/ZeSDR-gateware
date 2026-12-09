#
# layouts.py: the IQ stream's own layouts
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
# The IQ stream's own layouts, declared once (IF-001). The layouts of the
# interfaces the block is given are their owners': sample_rx and sample_tx of
# bitqan/rfic, the slot's of bitqan/slots, the memory's of the library's AXI
# masters.
#
#   rx_sample  a packet of samples, one a word, of the "starting" kind:
#              the facts are valid from the first word (`begin`) to the
#              last; a cut packet ends with one more word, `last` and
#              `error`, whose `data` means nothing. Its source, the
#              cutter, cannot be held back. Crosses rfic to sys.
#   tx_set     a packet of sets, one a word, of the starting kind; a
#              channel not in `channels` is 0; `at_once`: the packet's
#              time is 0. Waits. Crosses sys to rfic.
#   ring_word  a packet as the ring stores it, `last` with its last word;
#              one more word with `last` and `error` ends a cut packet.
#              Waits.
#   ring_read  the words of the ring's packets, one after the other,
#              without frames. Waits.
#   announce   the host's space, one word that never waits: `valid`
#              high for one clock, from a register; the sink has no
#              `ready`.
#   plan       a packet played, for the cutter in full duplex: one word
#              that never waits, as announce.
#
# A sample's `data` is the packet's 24 bits: I in bits 11 to 0, Q in bits
# 23 to 12, the first byte bits 7 to 0.
#
# Beside the layouts, the header in gateware, written once for the check,
# the ring, the unpack and the sender: a field's bits in its word
# (header_field), and a packet's bytes from its sets and channels
# (sample_bytes_expr, packet_bytes_expr), as packets.py computes them in
# Python.

from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.time_base import TIME_BITS
from bitqan.iqstream.format import IQ
from bitqan.iqstream.packets import IQ_HEADER_SIZE, IQ_SAMPLE_SIZE, word_field
from bitqan.rfic.layouts import RFIC_BOTH_CHANNELS, RFIC_CHANNELS, RFIC_SAMPLES
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS

# The widths the layouts take from the packet's description and from the
# sample interface.
IQ_SETS_BITS = word_field(IQ, "sets")[2]
IQ_FREE_KB_BITS = word_field(IQ, "free_kb")[2]
IQ_SAMPLE_BITS = 2 * RFIC_SAMPLE_BITS
IQ_WORD_BITS = 32

# The receive settings of row 30 (`iq_rx_channels`, `iq_rx_sets`,
# `iq_duplex`): name, width and the register's reset value; `sets` 242 is
# a packet of two channels in 1 472 bytes. The SettingLatch takes them
# with their resets, the cutter its fields, Registers the reset. Beside
# them `has_sets`, `sets` not 0, derived in front of the latch, so that
# the cutter compares no 16 bits with 0 in its clock (ARCH-062).
IQ_RX_SETS_RESET = 242
IQ_RX_SETTINGS = [("channels", RFIC_CHANNELS, 0), ("sets", IQ_SETS_BITS, IQ_RX_SETS_RESET),
                  ("has_sets", 1, int(IQ_RX_SETS_RESET != 0)), ("duplex", 1, 0)]

# A type 1 packet's bytes at most: the header and the most sets of both
# channels, 16 + 3 x 65 535 x 2.
IQ_PACKET_BYTES_BITS = (IQ_HEADER_SIZE +
                        IQ_SAMPLE_SIZE * RFIC_CHANNELS * (2**IQ_SETS_BITS - 1)).bit_length()


def header_field(word, fmt, name):
    """The bits of a packet's word that hold a header field, as gateware.

    word: the word of IQ_WORD_BITS that holds the field (word_field()
          names it).
    fmt:  the format, IQ or IQ_RING.
    name: the field's name.
    Returns a slice of `word`: with little-endian numbers a field inside a
    word is one."""
    _, bit, bits = word_field(fmt, name)
    return word[bit:bit + bits]


def sample_bytes_expr(sets, channels):
    """A type 1 packet's bytes of samples, as gateware: 3 a sample, for
    both channels or for one. A mask of 0 makes no packet of samples, and
    counts as one channel.

    sets, channels: Migen values, the packet's sets and its mask.
    Returns a Migen value."""
    return (IQ_SAMPLE_SIZE * sets) << (channels == RFIC_BOTH_CHANNELS)


def packet_bytes_expr(sets, channels):
    """A type 1 packet's bytes, as gateware: its header and its samples'
    (packets.packet_bytes() in Python).

    sets, channels: Migen values, as sample_bytes_expr() takes them.
    Returns a Migen value of at most IQ_PACKET_BYTES_BITS."""
    return IQ_HEADER_SIZE + sample_bytes_expr(sets, channels)

# A packet's facts as they cross with its words.
_FACTS = [("time", TIME_BITS), ("sets", IQ_SETS_BITS), ("channels", RFIC_CHANNELS)]

rx_sample = EndpointDescription(
    [("data", IQ_SAMPLE_BITS), ("begin", 1), ("error", 1)], _FACTS)

tx_set = EndpointDescription(
    [*RFIC_SAMPLES, ("begin", 1)],
    _FACTS + [("at_once", 1)])

ring_word = EndpointDescription([("data", IQ_WORD_BITS), ("error", 1)])

ring_read = EndpointDescription([("data", IQ_WORD_BITS)])

announce = EndpointDescription([("free_kb", IQ_FREE_KB_BITS)])

plan = EndpointDescription([("sets", IQ_SETS_BITS), ("has_sets", 1)])
