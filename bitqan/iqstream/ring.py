#
# ring.py: the IQ stream's transmit ring in the PS's memory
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
# The IQ stream's ring: whole packets kept in a stretch of the PS's memory
# until the player wants them, and their words given back in order
# (REQ-IQ-004). A packet is in the ring whole or not at all: it counts as there
# with the answer of its last run, and only then may the reader ask for it. The
# two AXI masters are IQStream's; the ring sees their streams and gives runs.
#
# Three pointers, counts of words one bit wider than the ring, so that
# full and empty differ: `wr` the end of the last whole packet, `req` the
# next word to ask the port for, `rd` the next word the port delivers. A
# word's address is the ring's base and the pointer's lower bits put side
# by side: the base has every bit of the ring's span 0.

from migen import Cat, Constant, If, Mux, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream
from litex.soc.interconnect.stream import EndpointDescription

from bitqan.common.axi_bursts import (AXI_ADDRESS_BITS, AXI_CMD, AXI_READ_DATA, AXI_RUN_BITS,
                                      AXI_WRITE_DATA, AXI_WRITE_DONE)
from bitqan.common.queue import Queue
from bitqan.iqstream.format import IQ_RING
from bitqan.iqstream.layouts import (IQ_FREE_KB_BITS, IQ_PACKET_BYTES_BITS, header_field,
                                     ring_read, ring_word, sample_bytes_expr)
from bitqan.iqstream.packets import (IQ_FREE_KB_MORE, IQ_FREE_UNIT, IQ_HEADER_SIZE,
                                     IQ_RING_SKIPPED_SIZE, IQ_WORD_SHIFT, IQ_WORD_SIZE)
from bitqan.net.frame import NET_LENGTH_BITS
from bitqan.rfic.layouts import RFIC_CHANNELS

# The read-ahead's words, and the longest read run.
RING_READ_AHEAD = 1024
RING_READ_RUN = 256

# The words a count of `free_kb` stands for, as a shift.
RING_KB_SHIFT = (IQ_FREE_UNIT // IQ_WORD_SIZE).bit_length() - 1

# A word's bytes, all written; none written.
RING_ALL_LANES = (1 << IQ_WORD_SIZE) - 1
RING_NO_LANES = 0

# The sink's stage: a word with the bytes of samples that its fields `sets`
# and `channels` ask for, made as the word enters the stage; only a
# packet's first word's are read.
RING_STAGED = EndpointDescription(ring_word.payload_layout +
                                  [("samples", IQ_PACKET_BYTES_BITS)])


class Ring(LiteXModule):
    """Keeps whole packets of words in the PS's memory and gives their
    words back in order.

    Streams:  `sink` (ring_word, in): packets from the check's skid; held
              while the port is busy; through a full register stage.
              `source` (ring_read, out): the words read ahead; the
              read-ahead queue's registered output; may wait.
              `write_cmd`, `write_data` (AXI_CMD, AXI_WRITE_DATA, out) and
              `write_done` (AXI_WRITE_DONE, in): the AXIWriter's streams.
              `read_cmd` (AXI_CMD, out) and `read_data` (AXI_READ_DATA, in):
              the AXIReader's.
    Signals:  `run` (in): from the flush; low: stop and empty.
              `space` (out, 16): a register, the free space in units of
              1 024 bytes, at most 0xFFFF; 0 while `run` is low.
              `taken`, `overflow`, `fault` (out): one clock each, from
              registers: a packet was taken in; one found no room; the port
              answered with an error.
              `empty` (out): a register: stopped, at rest, the pointers at
              0, the read-ahead empty.
    Registers: none of software's.
    Clock domains: one, `sys`.

    ring_base:  the ring's first byte; its bits below the ring's span are 0.
    ring_words: the ring's words, a power of two.
    """

    def __init__(self, ring_base, ring_words):
        """Builds the ring; the parameters are the class's. Raises
        ValueError for a size that is no power of two or a base with bits
        inside the ring's span."""
        span = ring_words.bit_length() - 1
        if ring_words != 2**span or ring_base % (IQ_WORD_SIZE * ring_words):
            raise ValueError("the ring is a power of two of words, at a base aligned to its size")
        self.sink = stream.Endpoint(ring_word)
        self.source = stream.Endpoint(ring_read)
        self.write_cmd = stream.Endpoint(AXI_CMD)
        self.write_data = stream.Endpoint(AXI_WRITE_DATA)
        self.write_done = stream.Endpoint(AXI_WRITE_DONE)
        self.read_cmd = stream.Endpoint(AXI_CMD)
        self.read_data = stream.Endpoint(AXI_READ_DATA)
        self.run = Signal()
        self.space = Signal(IQ_FREE_KB_BITS)
        self.taken = Signal()
        self.overflow = Signal()
        self.fault = Signal()
        self.empty = Signal()

        # The three pointers, the free words, and the stop after a fault.
        self.wr = Signal(span + 1)
        self.req = Signal(span + 1)
        self.rd = Signal(span + 1)
        self.free = Signal(span + 1)
        self.broken = Signal()
        self.span, self.ring_words = span, ring_words
        self.base = ring_base >> (span + 2)

        # The sink's full stage (IF-002) and the read-ahead, block RAM. The
        # stage takes beside each word the bytes of samples its header fields
        # ask for, the product of `sets` and the channels, so that the packet's
        # size behind the stage is one sum and not the product and the sum one
        # path (ARCH-062).
        self.stage = stream.Buffer(RING_STAGED, pipe_valid=True, pipe_ready=True)
        self.ahead = Queue(ring_read, RING_READ_AHEAD, "block")
        sets = header_field(self.sink.data, IQ_RING, "sets")
        channels = header_field(self.sink.data, IQ_RING, "channels")[:RFIC_CHANNELS]
        self.comb += [
            self.sink.connect(self.stage.sink),
            self.stage.sink.samples.eq(sample_bytes_expr(sets, channels)),
            self.ahead.source.connect(self.source),
        ]

        self._writer()
        self._reader()
        self._state()

    def address(self, pointer):
        """The byte address of a pointer's word: the base and the
        pointer's lower bits side by side."""
        return Cat(Constant(0, 2), pointer[:self.span],
                   Constant(self.base, AXI_ADDRESS_BITS - 2 - self.span))

    def to_end(self, pointer):
        """The words from a pointer's word to the ring's end."""
        return self.ring_words - pointer[:self.span]

    def _writer(self):
        """Writing, a packet at a time, from the sink's stage."""
        word = self.stage.source

        # A packet's words fit the slot's length: the check passed it with
        # the length its header asks (NET_LENGTH_BITS bytes, so fewer words
        # than a run holds), and a frame that ends sooner is spoiled below.
        count = Signal(NET_LENGTH_BITS, reset_less=True)
        left = Signal(NET_LENGTH_BITS, reset_less=True)
        run_left = Signal(AXI_RUN_BITS, reset_less=True)
        cursor = Signal(len(self.wr), reset_less=True)
        left_zero = Signal(reset_less=True)     # `left` is 0.
        run_one = Signal(reset_less=True)       # `run_left` is 1.
        cut = Signal()          # A word with `error`, or `last` early: spoiled.
        failed = Signal()       # The port answered a run with an error.
        ended = Signal()        # Its last word was taken from the stage.
        no_room = Signal()      # Skipped for want of room.

        # The packet's words: its bytes from the second word on, rounded
        # up to a word, from the bytes of samples the stage took with its
        # first word (packets.ring_words()).
        size = Signal(NET_LENGTH_BITS)
        self.comb += size.eq((IQ_HEADER_SIZE - IQ_RING_SKIPPED_SIZE + IQ_WORD_SIZE - 1 +
                              word.samples) >> IQ_WORD_SHIFT)

        # The words from `wr` to the ring's end, in a register a clock
        # behind `wr`, so that the subtraction and the run's choice are
        # not one path (ARCH-062). The run's choice is made in SIZE, at
        # least a clock after `wr` last moved: it moves as a packet ends,
        # or returns to 0 at rest with no word waiting, and the writer
        # leaves REST only with a word.
        wr_to_end = Signal(len(self.wr), reset_less=True)
        self.sync += wr_to_end.eq(self.to_end(self.wr))

        # A run: from the cursor, the packet's words left or the words to
        # the ring's end, whichever is fewer. A register, made when the
        # cursor is set, so that the command's words go to the AXIWriter
        # from a register (IF-002, ARCH-062). A run that is not the packet's
        # last ends at the ring's end, so the next starts at its beginning.
        run_words = Signal(AXI_RUN_BITS, reset_less=True)

        def fewer(words, to_end):
            """The run's words: `words` or `to_end`, whichever is fewer."""
            return Mux(words < to_end, words, to_end)

        self.comb += [
            self.write_cmd.address.eq(self.address(cursor)),
            self.write_cmd.words.eq(run_words),
        ]

        # A packet ends at its `last`, whatever its header says: a `last`
        # before the packet's counted last word spoils it as `error` does, so
        # that its words are never taken for the next packet's. The check
        # passes no such packet; the ring keeps the stream's frames all the
        # same. The packet's last word is known from two flags, registers set
        # with `left` and `run_left`, so that no comparison of 16 bits stands
        # in front of the word's way (ARCH-062).
        final = Signal()
        early = Signal()
        self.comb += [
            final.eq(left_zero & run_one),
            early.eq(word.valid & word.last & ~final),
        ]

        # The answer of a run: whether the packet has a second, and the
        # answer that ends it.
        answered = Signal()
        more = Signal()
        done = Signal()
        self.comb += [
            answered.eq(self.write_done.valid & self.write_done.ready),
            more.eq(~left_zero & ~cut & ~self.write_done.error),
            done.eq(answered & ~more),
        ]

        self.writer = fsm = FSM(reset_state="REST")
        fsm.act("REST",
            # 1. A packet's first word waits; stopped or broken, it is
            #    dropped; else its words are counted.
            If(word.valid,
                NextValue(count, size),
                NextValue(no_room, 0),
                If(~self.run | self.broken, NextState("SKIP")).Else(NextState("SIZE")),
            ),
        )
        fsm.act("SIZE",
            # 2. The words against the free space.
            If(count > self.free,
                NextValue(no_room, 1),
                NextState("SKIP"),
            ).Else(
                NextValue(left, count),
                NextValue(left_zero, count == 0),
                NextValue(cursor, self.wr),
                NextValue(run_words, fewer(count, wr_to_end)),
                NextValue(cut, 0),
                NextValue(failed, 0),
                NextValue(ended, 0),
                NextState("COMMAND"),
            ),
        )
        fsm.act("COMMAND",
            # 3. One run.
            self.write_cmd.valid.eq(1),
            If(self.write_cmd.ready,
                NextValue(run_left, run_words),
                NextValue(run_one, run_words == 1),
                NextValue(left, left - run_words),
                NextValue(left_zero, left == run_words),
                NextValue(cursor, cursor + run_words),
                NextValue(run_words, fewer(left - run_words, self.ring_words)),
                NextState("DATA"),
            ),
        )
        fsm.act("DATA",
            # 4. The run's words from the stage; a word with `error`, or
            #    one with `last` before the packet's last word, spoils the
            #    packet: it and the rest of the run are sent with `be` 0,
            #    and nothing more is taken from the stage. A word goes to
            #    the writer whenever the stage offers one or the packet is
            #    spoiled, so that whether it spoils the packet chooses its
            #    lanes and not its `valid` (ARCH-062).
            self.write_data.data.eq(word.data),
            self.write_data.valid.eq(cut | word.valid),
            If(cut | word.error | early,
                self.write_data.be.eq(RING_NO_LANES),
            ).Else(
                self.write_data.be.eq(RING_ALL_LANES),
                word.ready.eq(self.write_data.ready),
            ),
            If(self.write_data.valid & self.write_data.ready,
                NextValue(run_left, run_left - 1),
                NextValue(run_one, run_left == 2),
                If(word.error | early, NextValue(cut, 1)),
                If(word.ready & word.last, NextValue(ended, 1)),
                If(run_one, NextState("ANSWER")),
            ),
        )
        fsm.act("ANSWER",
            # 5. The run's answer: an error fails the packet; one that went
            #    round the ring's end has a second run; what the stage still
            #    holds of a spoiled packet is dropped.
            self.write_done.ready.eq(1),
            If(answered,
                If(self.write_done.error, NextValue(failed, 1)),
                If(more,
                    NextState("COMMAND"),
                ).Elif(ended,
                    NextState("REST"),
                ).Else(
                    NextState("DRAIN"),
                ),
            ),
        )
        fsm.act("DRAIN",
            # What is left of a spoiled packet, dropped without an event.
            word.ready.eq(1),
            If(word.valid & word.last, NextState("REST")),
        )
        fsm.act("SKIP",
            # 6. A packet dropped to its `last`.
            word.ready.eq(1),
            If(word.valid & word.last, NextState("REST")),
        )

        # The events and `wr`: a whole packet moves `wr` and is taken; one the
        # port failed is taken and moves nothing; one the check cut, or one
        # spoiled by an early `last`, neither. A packet skipped is taken while
        # stopped or broken, an overflow for want of room, nothing if the check
        # cut it.
        whole = Signal()
        skipped = Signal()
        self.comb += [
            whole.eq(~failed & ~self.write_done.error),
            skipped.eq(fsm.ongoing("SKIP") & word.valid & word.last & ~word.error),
        ]
        self.sync += [
            self.taken.eq(done & ~cut | skipped & ~no_room),
            self.overflow.eq(skipped & no_room),
            If(done & ~cut & whole, self.wr.eq(self.wr + count)),
        ]
        self.write_fault = answered & self.write_done.error

    def _reader(self):
        """Reading ahead: runs of up to 256 words from `req`, while the
        read-ahead has room for all of them; each word moves `rd`."""
        # The words written and not yet asked for, and those to the ring's
        # end, in registers a clock behind `wr` and `req`, so that the
        # subtractions and the run's choice are not one path (ARCH-062).
        # While the reader rests `req` stands and `wr` only grows, so a
        # length taken from them a clock late asks for no word that is not
        # there. While stopped, when the pointers may return to 0, the
        # words ahead are 0, and so is the run's length. The read-ahead's
        # room is a register a clock behind its `level` as well: while the
        # reader rests the queue only gives words, so a room a clock old is
        # never more than there is, but in the first clock of the rest,
        # behind the run's last word, when the run's length is still 0.
        # Signed, as the difference is, so that a `level` above
        # RING_READ_AHEAD leaves no room.
        n = Signal(AXI_RUN_BITS, reset_less=True)
        ahead = Signal(len(self.wr), reset_less=True)
        to_end = Signal(len(self.wr), reset_less=True)
        room = Signal((len(self.ahead.level) + 1, True), reset_less=True)
        self.sync += [
            ahead.eq(Mux(self.run, self.wr - self.req, 0)),
            to_end.eq(self.to_end(self.req)),
            room.eq(RING_READ_AHEAD - self.ahead.level),
        ]
        go = Signal()
        self.comb += go.eq(self.run & ~self.broken & (n != 0) & (n <= room))
        self.comb += [
            self.read_cmd.address.eq(self.address(self.req)),
            self.read_cmd.words.eq(n),
        ]

        # One run at a time; its words into the read-ahead, unless they
        # bring an error or the ring is broken.
        data = self.read_data
        self.reader = fsm = FSM(reset_state="REST")
        fsm.act("REST",
            # The run's length is taken while the reader rests and does not
            # start, so that the command asks for what was checked; it is 0
            # again once the command is given.
            If(go,
                NextState("COMMAND"),
            ).Else(
                NextValue(n, Mux(~self.run, 0,
                             Mux(ahead < to_end,
                                 Mux(ahead < RING_READ_RUN, ahead, RING_READ_RUN),
                                 Mux(to_end < RING_READ_RUN, to_end, RING_READ_RUN)))),
            ),
        )
        fsm.act("COMMAND",
            self.read_cmd.valid.eq(1),
            If(self.read_cmd.ready,
                NextValue(self.req, self.req + n),
                NextValue(n, 0),
                NextState("DATA"),
            ),
        )
        fsm.act("DATA",
            data.ready.eq(1),
            self.ahead.sink.valid.eq(data.valid & ~data.error & ~self.broken),
            self.ahead.sink.data.eq(data.data),
            If(data.valid & data.last, NextState("REST")),
        )
        self.sync += If(data.valid & data.ready, self.rd.eq(self.rd + 1))
        self.read_fault = data.valid & data.ready & data.error

    def _state(self):
        """The fault, the stop after it, the free space, the pointers'
        return to 0 when stopped, `empty`."""
        fault = Signal()
        self.comb += fault.eq(self.write_fault | self.read_fault)
        self.sync += [
            self.fault.eq(fault),
            If(~self.run, self.broken.eq(0)).Elif(fault, self.broken.eq(1)),
            self.free.eq(self.ring_words - (self.wr - self.rd)),
        ]

        # The space as a header announces it: 0 while stopped.
        kb = Signal(max(1, len(self.free) - RING_KB_SHIFT))
        self.comb += kb.eq(self.free >> RING_KB_SHIFT)
        self.sync += self.space.eq(Mux(~self.run, 0,
                                       Mux(kb > IQ_FREE_KB_MORE, IQ_FREE_KB_MORE, kb)))

        # Stopped, both at rest, nothing offered: the pointers return to 0;
        # `empty` once the read-ahead offers nothing.
        rest = Signal()
        self.comb += rest.eq(~self.run & self.writer.ongoing("REST") &
                             self.reader.ongoing("REST") & ~self.stage.source.valid)
        self.sync += [
            If(rest,
                self.wr.eq(0), self.req.eq(0), self.rd.eq(0),
            ),
            self.empty.eq(rest & (self.wr == 0) & (self.req == 0) & (self.rd == 0) &
                          (self.ahead.level == 0) & ~self.ahead.source.valid),
        ]
