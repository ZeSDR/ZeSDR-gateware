#
# segment.py: Segment, a frame passed, a TCP job cut into segments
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
# Linux's MAC's Segment (REQ-NET-007): passes a frame's runs to the packer, and
# cuts a TCP segmentation job into segments, each a frame of its own with the
# job's headers in front, as Linux's own tcp_gso_segment makes them. The
# headers pass the one Pack twice: once into a memory of 32 words, once per
# segment out of it with this segment's fields; the payload's bytes pass it
# once. Every run goes into the Pack from a register, `cur` or `hdr`, and the
# one place runs are cut is PAYLOAD. A segment's checksums are left blank for
# the shared path to write (`fill` 1, ARCH-014).
#
# A job given up by TxDma ends with a run of `last` and `error`; what of it
# reached the Pack ends with `error` there; a job refused here counts in
# `dropped` only when it ends without `error`: one job, one count.

from types import SimpleNamespace

from migen import Cat, Constant, If, Memory, Mux, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.gem import layouts as gem
from bitqan.gem.pack import Pack
from bitqan.net import frame as net

# The header memory: 32 words of 32 bits, GEM_SEGMENT_HEADER_MAX_SIZE.
SEGMENT_HEADER_WORDS = gem.GEM_SEGMENT_HEADER_MAX_SIZE // net.NET_WORD_SIZE

# The fields of a segment's headers are bitqan/net's places in a frame, network
# order: the TCP flags' byte behind the data offset's, the checksum at its
# offset in TCP's header. TCP's flags FIN, PSH and CWR.
SEGMENT_TCP_FLAGS = net.NET_TCP_OFFSET_PLACE + 1
SEGMENT_TCP_CHECKSUM = net.NET_TCP_PLACE + net.NET_TCP_CHECKSUM_OFFSET
SEGMENT_FIN, SEGMENT_PSH, SEGMENT_CWR = 0x01, 0x08, 0x80


def lane(place):
    """The word and the lane of a frame's byte `place`."""
    return place // net.NET_WORD_SIZE, place % net.NET_WORD_SIZE


def least(a, b):
    """The smaller of two values (Migen values)."""
    return Mux(a < b, a, b)


class Segment(LiteXModule):
    """Passes a frame; cuts a segmentation job into TCP segments.

    Streams, all in sys:
      job     sink, gem.job: a frame's facts; taken when the frame before
              is done.
      runs    sink, gem.run: the frame's or the job's bytes; held while a
              segment's headers go out and by the packer.
      source  net.frame, arriving, may wait: `linux_tx`; `fill` with the
              last word; `length`, `slot`, `csum` 0. The Pack's full
              register stage, `valid` gated by the register `keeping`.
    Signals:
      segmented  out, a pulse: a job is cut.
      segments   out, a pulse: a segment is begun.
      dropped    out, a pulse: a job that could not be cut has ended
                 without `error`.
    Registers: none of the bus. Clock domain: sys.
    """

    def __init__(self):
        """Builds the segmenter: its registers, the run `cur`, the header
        memory and a segment's header words, then its states."""
        self.job = stream.Endpoint(gem.job)
        self.runs = stream.Endpoint(gem.run)
        self.source = stream.Endpoint(net.frame)
        self.segmented = Signal()
        self.segments = Signal()
        self.dropped = Signal()
        self.pack = Pack()
        self.fsm = FSM(reset_state="FRAME")

        r = self._registers()
        self._cur(r)
        self._memory(r)
        self._header(r)
        self._frame_states(r)
        self._job_states(r)
        self._segment_states(r)

    def _registers(self):
        """The three pulses, the job's facts and `keeping`, with the
        source behind the Pack. Returns the namespace that the other
        phases add to."""
        pack = self.pack

        # The three pulses, each a register a clock after its state.
        r = SimpleNamespace(segmented=Signal(), segments=Signal(), dropped=Signal())
        r.cur_valid = Signal()                  # `cur` holds a run.
        self.sync += [self.segmented.eq(r.segmented), self.segments.eq(r.segments),
                      self.dropped.eq(r.dropped)]

        # The job's facts, taken with its word.
        r.kind = Signal(gem.GEM_KIND_BITS, reset_less=True)
        r.head = Signal(gem.GEM_BUFFER_BITS, reset_less=True)
        r.mss = Signal(gem.GEM_BUFFER_BITS, reset_less=True)
        r.total = Signal(gem.GEM_TOTAL_BITS, reset_less=True)
        r.fill = Signal(reset_less=True)
        r.refused = Signal()

        # IF-002: the Pack's stage is the source; while `keeping` its
        # words go into the header memory instead.
        r.keeping = Signal()
        self.comb += [
            self.source.valid.eq(pack.source.valid & ~r.keeping),
            self.source.last.eq(pack.source.last),
            self.source.data.eq(pack.source.data),
            self.source.be.eq(pack.source.be),
            self.source.error.eq(pack.source.error),
            self.source.fill.eq(pack.source.fill),
            pack.source.ready.eq(r.keeping | self.source.ready),
        ]

        # `giving`: `cur`'s run goes into the Pack in this clock, where a
        # state offers it, as PASS, KEEP and PAYLOAD do with `cur_valid`.
        # It reads no state, so that what `cur` gives does not wait for the
        # state's choice of the Pack's `valid` (ARCH-062).
        r.giving = Signal()
        self.comb += r.giving.eq(r.cur_valid & pack.sink.ready)
        return r

    def _cur(self, r):
        """`cur`, one run taken from `runs`, and the segment's counts:
        what `cur` gives next and whether those are the segment's last,
        registers made from the values they will have."""
        runs = self.runs

        # `cur`: one run, taken from `runs` while it is empty or given
        # whole; none after a job's last run until the next job word.
        r.closed = Signal()
        r.cur_data = Signal(net.NET_DATA_BITS, reset_less=True)
        r.cur_skip = Signal(gem.GEM_SKIP_BITS, reset_less=True)
        r.cur_count = Signal(gem.GEM_COUNT_BITS, reset_less=True)
        r.cur_error, r.cur_last = Signal(reset_less=True), Signal(reset_less=True)
        r.given = Signal(gem.GEM_COUNT_BITS)    # Bytes of `cur` given in this clock.
        r.emptied = Signal()                    # `cur` given whole in this clock.
        r.load = Signal()
        self.comb += [
            runs.ready.eq((~r.cur_valid | r.emptied) & ~r.closed),
            r.load.eq(runs.valid & runs.ready),
        ]

        # The segment: payload bytes of the job left, of this segment, of
        # it still to send; what `cur` gives next and whether those are the
        # segment's last.
        r.left = Signal(gem.GEM_TOTAL_BITS, reset_less=True)
        r.seg = Signal(gem.GEM_BUFFER_BITS, reset_less=True)
        r.todo = Signal(gem.GEM_BUFFER_BITS, reset_less=True)
        r.take = Signal(gem.GEM_COUNT_BITS, reset_less=True)
        r.ends = Signal(reset_less=True)
        r.sizing = Signal()                     # SIZE: `todo` is set.
        r.smaller = Signal(gem.GEM_BUFFER_BITS)
        self.comb += r.smaller.eq(least(r.left, r.mss))

        # `cur` and `todo` as they will be.
        self.sync += [
            r.cur_valid.eq((r.cur_valid & ~r.emptied) | r.load),
            If(r.load,
                r.cur_data.eq(runs.data),
                r.cur_skip.eq(runs.skip),
                r.cur_error.eq(runs.error),
                r.cur_last.eq(runs.last),
                r.closed.eq(runs.last),
            ).Else(
                r.cur_skip.eq(r.cur_skip + r.given),
            ),
            r.cur_count.eq(Mux(r.load, runs.count, Mux(r.emptied, 0, r.cur_count - r.given))),
            r.todo.eq(Mux(r.sizing, r.smaller, r.todo - r.given)),
        ]

        # `take` and `ends` as they will be, each from registers alone and
        # chosen by what this clock does, so that no comparison follows
        # the handshake (ARCH-062):
        # a run loaded behind one given whole meets `todo` less that run's
        # bytes; a run loaded into an empty `cur` meets `todo` as it is;
        # else `cur` and `todo` as they stand. They are read only in
        # PAYLOAD with a run given, and after any other clock either `cur`
        # and `todo` stood (HEADER gives no run), or `cur` is empty, or the
        # segment ended: a run given in part gave all of `todo`.
        after_whole = Signal(gem.GEM_BUFFER_BITS)
        self.comb += after_whole.eq(r.todo - r.cur_count)
        self.sync += If(self.fsm.ongoing("PAYLOAD") & r.giving & r.load,
            r.take.eq(least(runs.count, after_whole)),
            r.ends.eq(after_whole <= runs.count),
        ).Elif(r.load,
            r.take.eq(least(runs.count, r.todo)),
            r.ends.eq(r.todo <= runs.count),
        ).Else(
            r.take.eq(least(r.cur_count, r.todo)),
            r.ends.eq(r.todo <= r.cur_count),
        )

    def _memory(self, r):
        """The header memory, read without a clock (LUT RAM), and what is
        taken of the headers as their words pass into it."""
        pack = self.pack
        self.specials.memory = memory = Memory(net.NET_DATA_BITS, SEGMENT_HEADER_WORDS)
        write = memory.get_port(write_capable=True)
        r.read = memory.get_port(async_read=True)
        self.specials += write, r.read
        r.written = Signal(max=SEGMENT_HEADER_WORDS + 1)
        r.index = Signal(max=SEGMENT_HEADER_WORDS + 1)
        r.words = Signal(max=SEGMENT_HEADER_WORDS + 1, reset_less=True)
        r.need = Signal(max=gem.GEM_SEGMENT_HEADER_MAX_SIZE + 1, reset_less=True)
        r.heads_in = Signal(reset_less=True)
        self.comb += r.read.adr.eq(r.index)
        r.identification = Signal(16, reset_less=True)
        r.sequence = Signal(32, reset_less=True)
        r.flags = Signal(8, reset_less=True)
        r.tcp_words = Signal(4, reset_less=True)
        r.ipv4_ok, r.tcp_ok, r.header_bad = Signal(), Signal(), Signal()
        word = pack.source.data
        r.passing = Signal()
        self.comb += [
            r.passing.eq(r.keeping & pack.source.valid),
            write.adr.eq(r.written),
            write.dat_w.eq(word),
            write.we.eq(r.passing & (r.written < SEGMENT_HEADER_WORDS)),
        ]

        # The facts taken, each from the word that holds it.
        def field(place):
            """The 16-bit field at `place`, network order, from its word."""
            return Cat(net.byte_of(word, place + 1), net.byte_of(word, place))

        sequence_low = net.NET_TCP_SEQUENCE_PLACE + 2
        captures = {
            lane(net.NET_ETHERTYPE_PLACE)[0]: [
                r.ipv4_ok.eq((field(net.NET_ETHERTYPE_PLACE) == net.NET_ETHERTYPE_IPV4)
                             & (net.byte_of(word, net.NET_IPV4_PLACE) == net.NET_IPV4_VERSION_IHL))],
            lane(net.NET_IPV4_IDENTIFICATION_PLACE)[0]: [
                r.identification.eq(field(net.NET_IPV4_IDENTIFICATION_PLACE))],
            lane(net.NET_IPV4_PROTOCOL_PLACE)[0]: [
                r.tcp_ok.eq(net.byte_of(word, net.NET_IPV4_PROTOCOL_PLACE) == net.NET_PROTOCOL_TCP)],
            lane(net.NET_TCP_SEQUENCE_PLACE)[0]: [
                r.sequence[16:32].eq(field(net.NET_TCP_SEQUENCE_PLACE))],
            lane(sequence_low)[0]: [r.sequence[0:16].eq(field(sequence_low))],
            lane(net.NET_TCP_OFFSET_PLACE)[0]: [
                r.tcp_words.eq(net.byte_of(word, net.NET_TCP_OFFSET_PLACE)[4:8]),
                r.flags.eq(net.byte_of(word, SEGMENT_TCP_FLAGS))],
        }
        self.sync += If(r.passing,
            r.written.eq(r.written + 1),
            *[If(r.written == number, *statements) for number, statements in captures.items()],
            If(pack.source.last, r.header_bad.eq(pack.source.error)),
        )

    def _header(self, r):
        """The fields of this segment, a header word as it leaves (the
        memory's word `index` with them in the place of the job's), and
        `hdr`, one header word as a run."""
        # The segment's fields, and its TCP flags: FIN and PSH in its last
        # segment, CWR in its first.
        r.ip_length = Signal(16, reset_less=True)
        r.first_segment, r.last_segment = Signal(), Signal()
        out_flags = Signal(8)
        self.comb += out_flags.eq(
            (r.flags & ~(SEGMENT_FIN | SEGMENT_PSH | SEGMENT_CWR)) |
            Mux(r.last_segment, r.flags & (SEGMENT_FIN | SEGMENT_PSH), 0) |
            Mux(r.first_segment, r.flags & SEGMENT_CWR, 0))
        fields = {
            net.NET_IPV4_TOTAL_PLACE: r.ip_length,
            net.NET_IPV4_IDENTIFICATION_PLACE: r.identification,
            net.NET_IPV4_CHECKSUM_PLACE: Constant(0, 16),
            net.NET_TCP_SEQUENCE_PLACE: r.sequence[16:32],
            net.NET_TCP_SEQUENCE_PLACE + 2: r.sequence[0:16],
            SEGMENT_TCP_CHECKSUM: Constant(0, 16),
        }

        # The header word: the memory's, each field over its bytes.
        header = Signal(net.NET_DATA_BITS)
        cases = {}
        for place, value in fields.items():
            number, at = lane(place)
            cases.setdefault(number, []).append(
                header[8 * at:8 * at + 16].eq(Cat(value[8:16], value[0:8])))
        number, at = lane(SEGMENT_TCP_FLAGS)
        cases.setdefault(number, []).append(header[8 * at:8 * at + 8].eq(out_flags))
        self.comb += [header.eq(r.read.dat_r),
                      *[If(r.index == n, *statements) for n, statements in cases.items()]]

        # `hdr`: one header word as a run, loaded from `header`.
        r.hdr_data = Signal(net.NET_DATA_BITS, reset_less=True)
        r.hdr_count = Signal(gem.GEM_COUNT_BITS, reset_less=True)
        r.hdr_final = Signal(reset_less=True)
        last_count = Signal(gem.GEM_COUNT_BITS)
        self.comb += last_count.eq(Mux(r.head[:net.NET_LANE_BITS] == 0, net.NET_WORD_SIZE,
                                          r.head[:net.NET_LANE_BITS]))
        r.load_hdr = Signal()
        self.sync += If(r.load_hdr,
            r.hdr_data.eq(header),
            r.hdr_count.eq(Mux(r.index == r.words - 1, last_count, net.NET_WORD_SIZE)),
            r.hdr_final.eq(r.index == r.words - 1),
            r.index.eq(r.index + 1),
        )

    def _from_cur(self, r, count, last, error):
        """`cur` into the Pack's sink: `count` of its bytes, `last`,
        `error`. Returns the statements."""
        sink = self.pack.sink
        return [sink.valid.eq(r.cur_valid), sink.data.eq(r.cur_data),
                sink.skip.eq(r.cur_skip), sink.count.eq(count),
                sink.last.eq(last), sink.error.eq(error)]

    def _frame_states(self, r):
        """FRAME, PASS and DROP: a frame's facts; a frame passes whole; a
        job that is not cut is taken to its last run."""
        fsm, job = self.fsm, self.job

        # FRAME: a frame's facts. A frame passes; a job is checked.
        fsm.act("FRAME",
            job.ready.eq(1),
            If(job.valid,
                NextValue(r.kind, job.kind),
                NextValue(r.head, job.head),
                NextValue(r.mss, job.mss),
                NextValue(r.total, job.total),
                NextValue(r.fill, job.fill),
                If(job.kind == gem.GEM_KIND_FRAME, NextState("PASS")).Else(NextState("JOB")),
            ),
        )
        self.sync += If(job.valid & job.ready, r.closed.eq(0))

        # PASS: the frame's runs to the Pack as they are, with `fill`.
        fsm.act("PASS",
            *self._from_cur(r, r.cur_count, r.cur_last, r.cur_error),
            self.pack.sink.fill.eq(r.fill),
            r.emptied.eq(r.giving),
            If(r.giving & r.cur_last, NextState("FRAME")),
        )

        # DROP: the job's runs taken to its last; a refused job counts if
        # that run has no `error`.
        fsm.act("DROP",
            r.emptied.eq(r.cur_valid),
            If(r.cur_valid & r.cur_last,
                r.dropped.eq(r.refused & ~r.cur_error),
                NextValue(r.refused, 0),
                NextState("FRAME"),
            ),
        )

    def _job_states(self, r):
        """JOB, VERDICT, DRAIN, KEEP, ABANDON and CHECK: a job checked, its
        headers kept in the memory and checked again."""
        fsm, pack, head = self.fsm, self.pack, r.head

        # JOB: refused when it is no TCP job, its headers are too short or too
        # long, it has no payload, no segment size, or a segment would be
        # longer than LINUX_TX_FRAME_MAX. The checks are a register of their
        # own, `unfit`, made in every clock from the job's facts and read by no
        # state but VERDICT: in JOB the facts stand, in VERDICT `unfit` is
        # theirs. So neither the checks nor the state's choice is behind the
        # other on one path (ARCH-062).
        unfit = Signal(reset_less=True)
        self.sync += unfit.eq(
            (r.kind != gem.GEM_KIND_TCP) | (head < gem.GEM_SEGMENT_HEADER_MIN_SIZE) |
            (head > gem.GEM_SEGMENT_HEADER_MAX_SIZE) | (r.total <= head) |
            (r.mss == 0) | (head + r.mss > net.LINUX_TX_FRAME_MAX))
        fsm.act("JOB", NextState("VERDICT"))
        fsm.act("VERDICT",
            NextValue(r.refused, unfit),
            If(unfit,
                NextState("DROP"),
            ).Else(
                NextValue(r.left, r.total - head),
                NextValue(r.words, (head + 3) >> 2),
                NextValue(r.need, head),
                NextValue(r.heads_in, 0),
                NextValue(r.written, 0),
                NextState("DRAIN"),
            ),
        )

        # DRAIN: the frame before has left the Pack.
        fsm.act("DRAIN", If(pack.idle, NextValue(r.keeping, 1), NextState("KEEP")))

        # KEEP: the job's first `head` bytes into the Pack as a frame of
        # their own, its words into the memory; the job given up before its
        # headers are in leaves through ABANDON. `need`, the bytes still to
        # come, and `heads_in` are registers, so that the run's comparison
        # is of 3 bits with 8 (ARCH-062).
        complete = r.cur_count >= r.need
        early = r.cur_last & ~complete
        fsm.act("KEEP",
            If(~r.heads_in,
                *self._from_cur(r, r.cur_count, complete | r.cur_last, r.cur_error | early),
                r.emptied.eq(r.giving),
                If(r.giving,
                    NextValue(r.need, r.need - r.cur_count),
                    NextValue(r.heads_in, complete),
                    If(early, NextState("ABANDON")),
                ),
            ),
            If(r.passing & pack.source.last,
                NextValue(r.keeping, 0),
                NextState("CHECK"),
            ),
        )
        fsm.act("ABANDON",
            If(pack.idle, NextValue(r.keeping, 0), NextState("FRAME")),
        )

        # CHECK: Ethernet, IPv4 without options, TCP, and nothing else in
        # the first buffer.
        fsm.act("CHECK",
            If(r.ipv4_ok & r.tcp_ok & (net.NET_TCP_PLACE + (r.tcp_words << 2) == head),
                r.segmented.eq(1),
                NextValue(r.first_segment, 1),
                NextState("SIZE"),
            ).Else(
                NextValue(r.refused, 1),
                NextState("DROP"),
            ),
        )

    def _segment_states(self, r):
        """SIZE, FIELDS, HEADER and PAYLOAD: one segment after another,
        its header words, then its part of the payload."""
        fsm, sink = self.fsm, self.pack.sink

        # SIZE, FIELDS: the segment's size, then its fields; the first
        # header word into `hdr`.
        fsm.act("SIZE",
            r.sizing.eq(1),
            NextValue(r.seg, r.smaller),
            NextValue(r.last_segment, r.left <= r.mss),
            NextValue(r.index, 0),
            NextState("FIELDS"),
        )
        fsm.act("FIELDS",
            NextValue(r.ip_length, r.head - net.NET_ETH_HEADER_SIZE + r.seg),
            r.segments.eq(1),
            r.load_hdr.eq(1),
            NextState("HEADER"),
        )

        # HEADER: the header words into the Pack, a word a clock.
        fsm.act("HEADER",
            sink.valid.eq(1),
            sink.data.eq(r.hdr_data),
            sink.count.eq(r.hdr_count),
            sink.error.eq(r.header_bad),
            If(sink.ready,
                If(r.hdr_final, NextState("PAYLOAD")).Else(r.load_hdr.eq(1)),
            ),
        )

        # PAYLOAD: `take` bytes of `cur`, the segment's last with `ends`. A
        # job's last run that does not complete the job, or comes with
        # `error`, ends the segment with `error`.
        whole = r.take == r.cur_count
        giving_up = r.cur_last & (r.cur_error | ~(r.ends & r.last_segment & whole))
        fsm.act("PAYLOAD",
            *self._from_cur(r, r.take, r.ends | giving_up, r.cur_error | giving_up),
            sink.fill.eq(1),
            If(r.giving,
                r.given.eq(r.take),
                r.emptied.eq(whole | giving_up),
                If(giving_up,
                    NextState("FRAME"),
                ).Elif(r.ends,
                    NextValue(r.left, r.left - r.seg),
                    NextValue(r.sequence, r.sequence + r.seg),
                    NextValue(r.identification, r.identification + 1),
                    NextValue(r.first_segment, 0),
                    If(~r.last_segment,
                        NextState("SIZE"),
                    ).Elif(r.closed & whole,
                        NextState("FRAME"),
                    ).Else(
                        NextState("DROP"),
                    ),
                ),
            ),
        )
