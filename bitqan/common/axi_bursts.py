#
# axi_bursts.py: what the AXI masters share: their layouts, the burst rule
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
# The part of the library's AXIWriter and AXIReader that both are built on,
# written once: the layouts of their streams, the burst contract, and the
# register stage at each channel of the PS's port. A run is cut into INCR
# bursts of whole 32-bit words that end at every 64-byte boundary of the
# address: 1 to 16 words, so that none crosses a 4 KiB boundary and none
# exceeds AXI3's 16. Every burst is modifiable (AxCACHE 3), which lets the PS's
# port pack two words into a beat of its own.

from migen import Cat, Mux, Replicate

from litex.soc.interconnect import stream
from litex.soc.interconnect.axi import BURST_INCR

from bitqan.common.ready_first_stage import ReadyFirstStage

# The bus: 32-bit words, AXI3's longest burst, 64 bytes a block.
AXI_ADDRESS_BITS = 32
AXI_WORD_BITS = 32
AXI_WORD_SIZE = 4                   # Bytes.
AXI_BURST_WORDS = 16                # The longest burst: one 64-byte block.
AXI_BLOCK_BITS = 6                  # The bits of a byte's place in a block.
AXI_RUN_BITS = 16                   # A run's words.

# AXI's codes for what every burst of the masters is, beside LiteX's
# BURST_INCR.
AXI_SIZE_WORD = 0b010               # 4 bytes a beat.
AXI_CACHE_MODIFIABLE = 0b0011       # Bufferable, modifiable.

# The masters' streams: a run to do, the words written, the answer to a
# written run, the words read.
AXI_CMD = stream.EndpointDescription([("address", AXI_ADDRESS_BITS), ("words", AXI_RUN_BITS)])
AXI_WRITE_DATA = stream.EndpointDescription([("data", AXI_WORD_BITS), ("be", AXI_WORD_SIZE)])
AXI_WRITE_DONE = stream.EndpointDescription([("error", 1)])
AXI_READ_DATA = stream.EndpointDescription([("data", AXI_WORD_BITS), ("error", 1)])


def block_words(address):
    """The words from `address` to the next 64-byte boundary, the most a
    burst from it may have.

    address: a byte's address (a Signal, a multiple of 4), or no more of
             it than its place in its block.
    Returns a Migen expression of 1 to 16.
    """
    return AXI_BURST_WORDS - address[2:AXI_BLOCK_BITS]


def burst_words(address, words):
    """The words of the next burst of a run: its words left, but no further
    than the next 64-byte boundary.

    address: the burst's first byte (a Signal, a multiple of 4), or no
             more of it than its place in its block.
    words:   the run's words left (a Signal, at least 1).
    Returns a Migen expression of 1 to 16.
    """
    to_boundary = block_words(address)
    return Mux(words < to_boundary, words, to_boundary)


def next_block(address):
    """Where the burst after the one at `address` starts: the next 64-byte
    boundary. A burst ends there, or it is its run's last, after which the
    run has no address (burst_words()). It reads no length, so that a
    master may take it into a register while the burst's length settles,
    and step its address without an adder in the path of its handshake
    (ARCH-062).

    address: the burst's first byte, AXI_ADDRESS_BITS bits.
    Returns an expression; its assignment to an address keeps the
    address's bits.
    """
    return Cat(Replicate(0, AXI_BLOCK_BITS), address[AXI_BLOCK_BITS:] + 1)


def address_word(channel, address, words):
    """The statements that offer a burst's address on `channel` (the
    fabric side of an `aw` or `ar` stage): `address`, `words` beats of a
    word each, INCR, modifiable. Returns the list of statements."""
    return [
        channel.addr.eq(address),
        channel.len.eq(words - 1),
        channel.burst.eq(BURST_INCR),
        channel.size.eq(AXI_SIZE_WORD),
        channel.cache.eq(AXI_CACHE_MODIFIABLE),
    ]


def port_stage(module, channel, to_port):
    """A full register stage at one channel of the PS's port, added to
    `module` (IF-002): every signal of the channel at the port is
    a register's output or ends in one, in both directions.

    The library's ReadyFirstStage, whose two ends are registers, with its
    sink on the side the channel comes from.

    channel: the port's channel (a stream of the AXIInterface).
    to_port: True for a channel the master drives (aw, w, ar), False for
             one the port drives (b, r).
    Returns the stage's fabric side: the sink the master offers into, or
    the source it takes from.
    """
    stage = ReadyFirstStage(channel.description)
    module.submodules += stage
    if to_port:
        module.comb += stage.source.connect(channel)
        return stage.sink
    module.comb += channel.connect(stage.sink)
    return stage.source
