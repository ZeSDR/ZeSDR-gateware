#
# streamer.py: Streamer, a spectrum's blocks as datagrams to slot 3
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
# The streamer of the spectrum engine (REQ-SPE-003, FMT-002, REQ-SPE-002): of a
# spectrum handed over by Banks, `block_count` datagrams of `block_size` bins
# from `block_start`, 8 or 16 bits a bin, each a header of the datagram's
# Format in front of its bins, whole in the payload queue before the slot sees
# it (ARCH-018). The block settings are the spectrum's facts, the set of the
# scan that took it (ARCH-078); the streamer reads no register.
#
# The datagram's way: the bins from Banks to the converter of the
# spectrum's width (16 bits as they are, the low byte first on the wire;
# 8 bits as bits 15 to 8), the Multiplexer, the library's PayloadSender:
# its Packetizer with the 28 bytes of the header, its PayloadQueue, whose
# sink is the register stage in front of its sums (COMP-001). A datagram
# is read into the queue as soon as the queue has room for it, the system
# design's rule of this store: a payload's place and the datagram's words,
# by the streamer's own count of what it put in and the slot took; the
# queue is never asked. A whole
# spectrum fits the queue (layouts.queue_size()), so the bank is free once
# its last datagram is in, while the wire still sends it. A spectrum is
# sent when every datagram is whole in the queue, else unsent, by the
# first reason found: a count, a size or a width of 0, the slot not set
# at a datagram's start, a block past the last bin, a datagram forgotten.
# Every datagram kept takes the next number of `sequence`, so that a gap in
# the numbers places a loss after the engine; one forgotten takes none.

from migen import If, Mux, Record, Signal, bits_for, log2_int
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.payload_queue import PAYLOAD_DATA_BITS, PAYLOAD_LANES
from bitqan.common.payload_sender import PayloadSender
from bitqan.slots.layouts import slot_status, slot_tx
from bitqan.spectrum_engine import layouts
from bitqan.spectrum_engine.format import SPECTRUM
from bitqan.spectrum_engine.packets import SPECTRUM_READER

# The datagram's header, in bytes.
STREAMER_HEADER_SIZE = SPECTRUM_READER.header.size

# The bins' layouts into the two converters, and the converters' words,
# which have no `error`: the streamer never gives a datagram up.
STREAMER_BINS16 = stream.EndpointDescription([("data", 16), ("be", 2)])
STREAMER_BINS8 = stream.EndpointDescription([("data", 8), ("be", 1)])
STREAMER_WORDS = stream.EndpointDescription([("data", PAYLOAD_DATA_BITS), ("be", PAYLOAD_LANES)])

# The converter of each width, by `bin_bytes`.
STREAMER_BYTES8 = 1
STREAMER_BYTES16 = 2


class Streamer(LiteXModule):
    """A handed-over spectrum's blocks as datagrams, whole, to slot 3.

    Streams:  `frame`, spectrum_engine.frame(n): the spectrum's facts, its
              block settings among them, taken when the streamer is done;
              `read`, spectrum_engine.read(n): a block's bins asked for;
              `block`, spectrum_engine.block: the bins; `source`, the
              slot's tx: whole payloads, the queue's register stage.
    Signals:  `status` (in): the slot's status record, `set` alone used;
              `sent`, `unsent` (out): one clock high per spectrum by its
              outcome, registers.
    Registers: none of the bus.
    Clock domains: one, `sys`.

    n: the FFT's size as a power of two.
    """

    def __init__(self, n):
        """Builds the streamer; the argument is the class's."""
        size = 2**n
        self.frame = frame = stream.Endpoint(layouts.frame(n))
        self.read = read = stream.Endpoint(layouts.read(n))
        self.block = block = stream.Endpoint(layouts.block)
        self.status = Record(slot_status)
        self.source = stream.Endpoint(slot_tx)
        self.sent = Signal()
        self.unsent = Signal()

        # The datagram's way: the converters, the Multiplexer and the
        # PayloadSender.
        self.conv16 = stream.StrideConverter(STREAMER_BINS16, STREAMER_WORDS)
        self.conv8 = stream.StrideConverter(STREAMER_BINS8, STREAMER_WORDS)
        self.mux = stream.Multiplexer(STREAMER_WORDS, 2)
        self.stage = stream.Buffer(STREAMER_WORDS, pipe_valid=True, pipe_ready=True)
        depth = layouts.queue_size(n)
        self.payload = PayloadSender(SPECTRUM, depth, layouts.SPECTRUM_QUEUE_PAYLOADS,
                                     data=STREAMER_WORDS)

        # The registers of a spectrum and of a datagram: its index, its
        # first bin and the bin behind its last, its words in the queue,
        # its outcome. `end` is made with `first`, by the same addition,
        # so that PACE compares a register with the spectrum's size and
        # no addition stands in front of the outcome (ARCH-062): the
        # next datagram's first bin is this one's `end`. Both fit n + 2
        # bits: a start and a size of n + 1 bits each, and `end` grows
        # only from a datagram within the spectrum.
        index = Signal(layouts.SPECTRUM_BLOCK_COUNT_BITS, reset_less=True)
        number = Signal(layouts.SPECTRUM_SEQUENCE_BITS)
        wide = Signal(reset_less=True)
        self._join(n, frame, block, index, number, wide)
        first = Signal(n + 2, reset_less=True)
        end = Signal(n + 2, reset_less=True)
        words = Signal(bits_for(depth), reset_less=True)
        sent = Signal(reset_less=True)
        self.comb += [read.start.eq(first), read.count.eq(frame.block_size)]

        # Room in the queue, counted here, conservatively (IF-004: the
        # queue is never asked): the payloads put in and not yet gone to
        # the slot, and the words free, less a datagram's words with each
        # payload kept, one more with each word the slot takes. The queue
        # frees both no later than that, so it never forgets a datagram.
        queued = Signal(bits_for(layouts.SPECTRUM_QUEUE_PAYLOADS))
        free = Signal(bits_for(depth), reset=depth)
        taken = self.source.valid & self.source.ready
        gone = taken & self.source.last
        self.sync += [
            If(self.payload.kept & ~gone, queued.eq(queued + 1)).Elif(
                gone & ~self.payload.kept, queued.eq(queued - 1)),
            free.eq(free + taken - Mux(self.payload.kept, words, 0)),
        ]
        room = (queued != layouts.SPECTRUM_QUEUE_PAYLOADS) & (free >= words)

        # The datagrams' number: one more with each datagram kept, after
        # its header has been taken with its first word (IF-003).
        self.sync += If(self.payload.kept, number.eq(number + 1))

        # The states.
        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE", If(frame.valid, NextState("CHECK")))
        fsm.act("CHECK",
            NextValue(index, 0), NextValue(first, frame.block_start),
            NextValue(end, frame.block_start + frame.block_size),
            NextValue(wide, frame.bin_bytes == STREAMER_BYTES16),
            NextValue(words, (STREAMER_HEADER_SIZE + frame.block_size * frame.bin_bytes
                              + PAYLOAD_LANES - 1) >> log2_int(PAYLOAD_LANES)),
            If((frame.block_count == 0) | (frame.block_size == 0) | (frame.bin_bytes == 0),
                NextValue(sent, 0), NextState("FREE"),
            ).Else(NextState("PACE")),
        )
        fsm.act("PACE",
            If(~self.status.set | (end > size),
                NextValue(sent, 0), NextState("FREE"),
            ).Elif(room,
                NextValue(read.valid, 1), NextState("READ"),
            ),
        )
        fsm.act("READ", If(read.ready, NextValue(read.valid, 0), NextState("FLOW")))
        # Flow: the datagram goes into the queue. Forgotten, which the
        # count of the room rules out, the spectrum is unsent and the
        # bank freed, so that a wrong count never stops the engine.
        fsm.act("FLOW",
            If(self.payload.dropped,
                NextValue(sent, 0), NextState("FREE"),
            ).Elif(self.payload.kept,
                If(index + 1 == frame.block_count,
                    NextValue(sent, 1), NextState("FREE"),
                ).Else(
                    NextValue(index, index + 1), NextValue(first, end),
                    NextValue(end, end + frame.block_size),
                    NextState("PACE"),
                ),
            ),
        )
        fsm.act("FREE", frame.ready.eq(1), NextState("IDLE"))
        self.sync += [
            self.sent.eq(fsm.ongoing("FREE") & sent),
            self.unsent.eq(fsm.ongoing("FREE") & ~sent),
        ]

    def _join(self, n, frame, block, index, number, wide):
        """Joins the datagram's way: the bins of `block` to the converter
        of the spectrum's width, the header's fields from the facts of
        `frame`, the datagram's `index` and its `number`, the
        PayloadSender's source to `source`. `wide` is the spectrum's width
        of 16 bits, a register taken in CHECK, so that the comparison of
        `bin_bytes` is not in the converters' paths (ARCH-062)."""
        # The bins: 16 bits as they are, 8 bits as their upper byte; the
        # Multiplexer selects the spectrum's width, which changes only between
        # spectra. A full register stage stands between it and the
        # PayloadSender, so that neither a converter's state nor the sender's
        # `ready` reaches the other's (ARCH-062); the header's facts stand
        # while a datagram is made, so its words a clock later meet the same.
        self.comb += [
            self.conv16.sink.valid.eq(block.valid & wide),
            self.conv16.sink.last.eq(block.last),
            self.conv16.sink.data.eq(block.value),
            self.conv16.sink.be.eq(2**STREAMER_BYTES16 - 1),
            self.conv8.sink.valid.eq(block.valid & ~wide),
            self.conv8.sink.last.eq(block.last),
            self.conv8.sink.data.eq(block.value[8:]),
            self.conv8.sink.be.eq(2**STREAMER_BYTES8 - 1),
            block.ready.eq(Mux(wide, self.conv16.sink.ready, self.conv8.sink.ready)),
            self.conv16.source.connect(self.mux.sink0),
            self.conv8.source.connect(self.mux.sink1),
            self.mux.sel.eq(~wide),
            self.mux.source.connect(self.stage.sink),
            self.stage.source.connect(self.payload.sink, omit={"param"}),
        ]

        # The header's fields, from registers that stand while a datagram
        # is made.
        sink = self.payload.sink
        self.comb += [
            sink.type.eq(SPECTRUM_READER.types["spectrum_block"]),
            sink.width.eq(frame.bin_bytes << 3),
            sink.fft_size.eq(n),
            sink.band.eq(frame.band),
            sink.scale.eq(frame.scale),
            sink.shift.eq(frame.shift),
            sink.sample_counter.eq(frame.time),
            sink.block_index.eq(index),
            sink.block_count.eq(frame.block_count),
            sink.block_start.eq(frame.block_start),
            sink.block_size.eq(frame.block_size),
            sink.sequence.eq(number),
        ]

        # The PayloadSender's whole datagrams to the slot.
        self.comb += self.payload.source.connect(self.source)
