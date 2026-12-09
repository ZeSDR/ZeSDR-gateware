#
# frame_queue.py: FrameQueue, whole frames kept or forgotten at their end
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
# The library's FrameQueue: whole frames stored and forwarded for a sender
# that cannot wait. Its sink never waits; it keeps or forgets a whole frame at
# the frame's last word, by its one rule and with its one counter, and nobody
# asks it for room (IF-004). A frame's facts are its parameters and leave with
# every word, from a register (IF-003, IF-002).
#
# The queue joins upstream's parts itself (COMP-004), as the waiting frame
# queue does: Migen's Memory for the words, in block RAM, with a write
# pointer that returns to the frame's start when the frame is given up, as
# upstream's does; LiteX's SyncFIFO for the frames' records,
# in LUT RAM; and the read side both queues share, read_frames(), which
# takes a frame's record with its first word, known from the stage's
# registered `last`, so that the memory's output reaches the forward
# register alone. Each of that register's bits from the memory keeps its
# enable as the flip-flop's own (Vivado's EXTRACT_ENABLE), so that every
# tile keeps its output register.
#
# Both queues are lean (ARCH-071): they store `data` and the frame marks
# alone and put `be` and `error` back behind the memory. Taking them off
# and putting them back are the library's one pair of functions,
# lean_strip() and lean_restore().
#
# A choice: a frame that ends with `error` is
# forgotten like one with `discard`: the stream convention's "a bad frame
# ends at the next frame queue".

from types import SimpleNamespace

from migen import Cat, If, Memory, Mux, Record, Replicate, Signal, bits_for, log2_int
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.queue import set_memory_kind

# The attribute that keeps a register's enable on its flip-flop's CE, so
# that the block RAM in front of it takes the register in whole (IF-002).
FRAME_QUEUE_ENABLE_KEPT = ("extract_enable", "yes")

# The payload of a layout that has the lean form, and the fact it needs:
# the frame's length in bytes.
LEAN_PAYLOAD = {"data", "be", "error"}
LEAN_LENGTH = "length"


def lean_description(description):
    """The description of what a lean queue stores: `data` alone as the
    payload, the parameters unchanged (ARCH-071).

    description: the stream's EndpointDescription; its payload must be
                 `data`, `be` and `error`, its parameters hold `length`.
    Returns an EndpointDescription. Raises ValueError for another layout.
    """
    payload = {name: width for name, width, *_ in description.payload_layout}
    params = {name for name, *_ in description.param_layout}
    if set(payload) != LEAN_PAYLOAD or LEAN_LENGTH not in params:
        raise ValueError(f"lean: the payload must be {sorted(LEAN_PAYLOAD)} and the "
                         f"parameters must hold {LEAN_LENGTH!r}")
    return stream.EndpointDescription([("data", payload["data"])], description.param_layout)


def lean_strip(sink, store_sink):
    """The statements that take `be` and `error` off a stream in front of
    a lean memory.

    sink:       the stream's endpoint, of the full layout.
    store_sink: the memory's sink, of lean_description()'s.
    Returns a list of combinational statements.
    """
    return [sink.connect(store_sink, omit={"be", "error"})]


def lean_restore(store_source, source):
    """The statements that put `be` and `error` back behind a lean memory:
    `be` is all ones but in a frame's last word, where it follows from
    `length` in bytes; `error` is 0, as a kept frame is never bad.

    store_source: what the memory gives, of lean_description()'s layout,
                  driven from registers.
    source:       the stream's endpoint, of the full layout.
    Returns a list of combinational statements.
    """
    return [
        store_source.connect(source, omit={"be", "error"}),
        source.be.eq(last_be(store_source.length, store_source.last, len(source.be))),
        source.error.eq(0),
    ]


def last_be(length, last, lanes):
    """A word's `be` in a frame whose words are full but for its last:
    all `lanes` bytes, but in the last word the bytes of `length` modulo
    `lanes`, all of them when that is 0. The lean queues, the slots' trim
    and the test stream take a word's `be` from it (COMP-001).

    length: the frame's bytes, a Migen value.
    last:   the word is the frame's last, a Migen value.
    lanes:  the bytes of a word, a power of 2.
    Returns an expression of `lanes` bits.
    """
    rest = length[:log2_int(lanes)]
    return Mux(last & (rest != 0), stream.byte_mask(rest, lanes), 2**lanes - 1)


def ring_next(pointer, depth):
    """The place after `pointer` in a ring of `depth` words. A pointer is
    an address with a bit above it, the lap, that flips each time the
    address wraps, so that a full ring and an empty one differ.

    pointer: the pointer, bits_for(depth - 1) + 1 bits.
    depth:   the ring's words, 2 or more, of any number.
    Returns an expression of the pointer's width or one bit wider; its
    assignment to a pointer keeps the pointer's bits.
    """
    # A power of two wraps by its carry into the lap; any other depth by a
    # comparison with its last address.
    if depth & (depth - 1) == 0:
        return pointer + 1
    address, lap = pointer[:-1], pointer[-1]
    return Mux(address == depth - 1, Cat(Replicate(0, len(address)), ~lap), pointer + 1)


def ring_full(newer, older):
    """Whether `newer` is a whole lap ahead of `older` in a ring of any
    depth: the same address, the other lap. An equality alone, without the
    pointers' difference, so that a frame queue's room is two levels of
    logic and no carry chain (ARCH-062).

    newer, older: pointers of ring_next()'s form, `newer` never more than
                  a lap ahead.
    Returns an expression of one bit.
    """
    return (newer[:-1] == older[:-1]) & (newer[-1] != older[-1])


def read_frames(module, words, records, store, source):
    """The read side of a frame queue, written once for both (FrameQueue,
    WaitingFrameQueue): the full register stage behind the memories, a
    frame's record taken with its first word and kept in a register for
    the frame's other words, `be` and `error` restored between the stage's
    halves. Whether a word is a frame's first is the `last` of the word
    taken before it, which stands in the forward register while that holds
    a word and is kept once the word has left; so the words' memory has the
    forward register as its one load and keeps its output register
    (IF-002), each of its bits with its
    enable on its flip-flop (FRAME_QUEUE_ENABLE_KEPT).

    module:  the queue, which the stage's two halves are added to.
    words:   an Endpoint of the stored payload and `last`, from the memory
             read with the clock; its `ready` is driven here.
    records: an Endpoint of the stored parameters, a frame's record a word,
             from a memory read without a clock; its `ready` is driven
             here.
    store:   the stored EndpointDescription, lean_description()'s.
    source:  the queue's source, of the full layout.
    Returns `first` and `taken`: whether the next word read is a frame's
    first, and whether a word is taken into the stage in this clock.
    """
    # IF-002: the full register stage, of upstream's two halves; the
    # lean form is restored between them, from the forward register.
    module.forward = forward = stream.PipeValid(store)
    module.backward = backward = stream.PipeReady(source.description)
    for bit in (forward.source.last, *forward.source.payload.flatten()):
        bit.attr.add(FRAME_QUEUE_ENABLE_KEPT)
    module.comb += [
        lean_restore(forward.source, backward.sink),
        backward.source.connect(source),
    ]

    # Whether the next word read is a frame's first: the `last` of the
    # word taken before it.
    after_last = Signal(reset=1)
    first = Signal()
    module.comb += first.eq(Mux(forward.source.valid, forward.source.last, after_last))
    module.sync += If(forward.source.valid, after_last.eq(forward.source.last))

    # A frame's first word waits for its record, which is read with it and
    # kept for the frame's other words. RST-001: the kept record is
    # datapath, without a reset.
    held = Record(store.param_layout)
    stream.set_reset_less(held)
    offered = Signal()
    taken = Signal()
    module.comb += [
        offered.eq(words.valid & (records.valid | ~first)),
        taken.eq(offered & forward.sink.ready),
        forward.sink.valid.eq(offered),
        words.connect(forward.sink, omit={"valid", "ready"}),
        forward.sink.param.raw_bits().eq(Mux(first, records.param.raw_bits(),
                                             held.raw_bits())),
        words.ready.eq(taken),
        records.ready.eq(taken & first),
    ]
    module.sync += If(taken & first, held.raw_bits().eq(records.param.raw_bits()))
    return first, taken


class FrameQueue(LiteXModule):
    """Frames stored and forwarded: a frame is offered only when all of it
    is in, with its facts beside every word; a frame that ends bad, is
    discarded or does not fit leaves no trace.

    Streams:  `sink`, of `layout`, an arriving frame stream: `ready` is
              always high, the parameters are read with the last word.
              `source`, of `layout`, a whole frame stream: the parameters
              valid with every word, the frame without a gap; registered.
    Signals:  `discard` (in): high with any word of a frame, the frame is
              given up. `dropped` (out): high for the one clock of the last
              word of a frame not kept, whatever the reason: the queue's
              one drop counter (LOSS-001).
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).
    Memories: the words in block RAM, read with the clock, its output
    register the stage's forward register; the records in LUT RAM.

    layout: the stream's EndpointDescription, of lean_description()'s
            kind: its payload `data`, `be` and `error`, its parameters the
            frame's facts, `length` in bytes among them. The memory holds
            `data` and the frame marks alone (ARCH-071).
    depth:  the words of payload, at least the longest frame; any
            number, a power of two the cheapest.
    frames: the frames that may wait whole.
    """

    def __init__(self, layout, depth, frames):
        """Builds the queue; the arguments are the class's. Raises
        ValueError for a layout the queue cannot store or a depth below
        2."""
        # The stream's two ends, and what the memories store of it.
        if depth < 2:
            raise ValueError(f"FrameQueue: a depth of {depth} is below 2")
        store = lean_description(layout)
        self.sink = stream.Endpoint(layout)
        self.source = stream.Endpoint(layout)
        self.discard = Signal()
        self.dropped = Signal()
        stored = stream.Endpoint(store)
        self.comb += lean_strip(self.sink, stored)

        q = self._memories(stored, depth, frames)
        self._write_side(q, stored, store, depth)
        self._read_side(q, store, depth)

    def _memories(self, stored, depth, frames):
        """The words' memory and the records' queue, and the pointers.

        stored: the sink's stream as stored.
        depth:  the words of payload. frames: the frames that may wait.
        Returns a namespace of the memory's ports, the word's width and
        the pointers' registers and signals."""
        # The words' memory, a word and its `last` each, in block RAM; the
        # records' queue in LUT RAM.
        q = SimpleNamespace(bits=len(stored.payload.raw_bits()))
        memory = Memory(q.bits + 1, depth)
        q.write = memory.get_port(write_capable=True)
        q.read = memory.get_port(has_re=True)
        self.specials += memory, q.write, q.read
        set_memory_kind(memory, "block")
        self.records = stream.SyncFIFO(
            stream.EndpointDescription(param_layout=stored.description.param_layout), frames)
        set_memory_kind(self.records, "lut")

        # A kept frame's record goes into its queue one clock after the
        # frame's last word, from a register (`pending`), so that the
        # decision to keep and the records' level are not one path
        # (ARCH-062). The reader needs the record
        # no earlier: its first word reaches the stage two clocks after
        # the last word.
        q.pending = Signal()

        # The frame the reader has begun keeps its place among the `frames`
        # until its last word is in the stage's forward register, as
        # upstream's record left its queue with the last word: `reading`
        # is high from its first word taken until then; so does the record
        # still pending. Each case is a comparison of the records' level
        # with a constant, without an adder (ARCH-062).
        q.reading = Signal()
        q.record_room = Signal()
        level = self.records.level
        self.comb += q.record_room.eq(Mux(q.reading & q.pending, level < max(frames - 2, 0),
                                      Mux(q.reading | q.pending, level < frames - 1,
                                          level < frames)))

        # The pointers, ring_next()'s, an address and its lap: the next
        # word to write, the frame under way's included; one past the last
        # word kept; the next word to read; the oldest word still stored,
        # the read register's or the next to read. The word in the read
        # register still counts as stored, as upstream counts it, so the
        # memory is full when the oldest is a lap behind the next to write.
        pointer_bits = bits_for(depth - 1) + 1
        q.written = Signal(pointer_bits)
        q.kept = Signal(pointer_bits)
        q.read_next = Signal(pointer_bits)
        q.oldest = Signal(pointer_bits)
        q.out_valid = Signal()
        q.room = Signal()
        self.comb += q.room.eq(~ring_full(q.written, q.oldest))
        return q

    def _write_side(self, q, stored, store, depth):
        """The write side: every word is written while the frame has lost
        none; at its last word the frame is kept, or the write pointer
        returns to its start. It is kept if no word found the memory full,
        it was never discarded nor ends bad, and its record has a place
        (IF-004).

        q:      _memories()'s namespace.
        stored: the sink's stream as stored. store: its description.
        depth:  the words of payload."""
        lost = Signal()
        given_up = Signal()
        keep = Signal()
        bad = self.discard | self.sink.error
        self.comb += [
            stored.ready.eq(1),
            q.write.adr.eq(q.written[:-1]),
            q.write.dat_w.eq(Cat(stored.payload.raw_bits(), stored.last)),
            q.write.we.eq(stored.valid & ~lost & q.room),
            keep.eq(stored.valid & stored.last & ~lost & q.room & ~given_up & ~bad &
                    q.record_room),
            self.records.sink.valid.eq(q.pending),
            self.records.sink.last.eq(1),
            self.dropped.eq(stored.valid & stored.last & ~keep),
        ]

        # The kept frame's record, from the register `pending` and the
        # parameters taken in every clock, into its queue in the next
        # clock. RST-001: the parameters are datapath, without a reset.
        record = Record(store.param_layout)
        stream.set_reset_less(record)
        self.comb += self.records.sink.param.raw_bits().eq(record.raw_bits())
        self.sync += [
            q.pending.eq(keep),
            record.raw_bits().eq(stored.param.raw_bits()),
        ]
        self.sync += If(stored.valid,
            given_up.eq(given_up | bad),
            If(~lost & q.room,
                q.written.eq(ring_next(q.written, depth)),
            ).Else(
                lost.eq(1),
            ),
            If(stored.last,
                lost.eq(0),
                given_up.eq(0),
                If(keep,
                    q.kept.eq(ring_next(q.written, depth)),
                ).Else(
                    q.written.eq(q.kept),
                ),
            ),
        )

    def _read_side(self, q, store, depth):
        """The read side: a kept word is read into the memory's read
        register while that is free or its word leaves; the words and
        their records out, whole, through the stage.

        q:     _memories()'s namespace. store: the stored description.
        depth: the words of payload."""
        words = stream.Endpoint(store)
        fetch = Signal()
        self.comb += [
            fetch.eq((q.read_next != q.kept) & (~q.out_valid | (words.valid & words.ready))),
            q.read.adr.eq(q.read_next[:-1]),
            q.read.re.eq(fetch),
            words.valid.eq(q.out_valid),
            words.payload.raw_bits().eq(q.read.dat_r[:q.bits]),
            words.last.eq(q.read.dat_r[q.bits]),
        ]
        self.sync += If(fetch,
            q.read_next.eq(ring_next(q.read_next, depth)),
            q.out_valid.eq(1),
        ).Elif(words.valid & words.ready,
            q.out_valid.eq(0),
        )

        # The oldest word stored moves on as the read register's word
        # leaves for the stage: the place it held is free.
        self.sync += If(words.valid & words.ready, q.oldest.eq(ring_next(q.oldest, depth)))

        # The frame begun counted until its last word is in the forward
        # register, from registers alone.
        first, taken = read_frames(self, words, self.records.source, store, self.source)
        forward = self.forward.source
        self.sync += If(taken & first,
            q.reading.eq(1),
        ).Elif(forward.valid & forward.last,
            q.reading.eq(0),
        )
