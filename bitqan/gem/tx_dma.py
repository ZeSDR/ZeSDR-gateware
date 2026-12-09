#
# tx_dma.py: TxDma, the transmit ring read in two walks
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
# Linux's MAC's TxDma (REQ-NET-007): reads the frames of the transmit ring,
# each as the runs of bytes of its buffers, and marks each as sent, as the
# driver's macb_tx_map, macb_start_xmit and macb_tx_complete expect. A frame's
# descriptors are read twice (ARCH-083): the first walk sizes the frame, the
# second reads its buffers by the first's count and length; a ring that is not
# as the first walk found it drops the frame, counted once.
#
# Disabling, or a new ring, gives the frame in work up at once ("Disabled
# means at once"): `abort` is looked at where a run ends, before a
# command, and in every clock the half waits for `job` or for the stage.
# No wait is without a way out: what a given-up frame still owes Segment
# (its job word, its ending run) is given in OWED, while the pointer and
# `going` act at once.

from types import SimpleNamespace

from migen import Cat, Constant, If, Mux, Record, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.axi_bursts import (AXI_BURST_WORDS, AXI_CMD, AXI_READ_DATA, AXI_WRITE_DATA,
                                      AXI_WRITE_DONE, burst_words)
from bitqan.common.ready_first_stage import ReadyFirstStage
from bitqan.gem import layouts as gem
from bitqan.gem.layouts import descriptor_field, one_word
from bitqan.net import frame as net

# The states in which the half is not going (TSR bit 3).
TX_QUIET = ("IDLE", "OWED_JOB", "OWED", "STOPPED")


class TxDma(LiteXModule):
    """Reads the frames of the transmit ring as runs of bytes and marks
    each as sent.

    Streams, all in sys:
      read_cmd    AXI_CMD, to HP1's reader: two words of a descriptor, or
                  1 to 16 words of a buffer.
      read_data   AXI_READ_DATA, from it: held while `runs` is held.
      write_cmd   AXI_CMD, to HP1's writer: one word.
      write_data  AXI_WRITE_DATA, to it: the first descriptor's control
                  word, marked used, all strobes set.
      write_done  AXI_WRITE_DONE, from it: its answer; never held.
      job         gem.job, to Segment: a frame's facts, before its runs;
                  driven from registers.
      runs        gem.run, to Segment: the frame's bytes in runs, `last`
                  with its last; a full register stage, its `ready` into
                  the half a register.
    Records:
      control     in, gem.tx_control: `enable` read in every clock,
                  `start` and `halt` pulses, `checksum` taken in FRAME,
                  `ring`, `ring_set`.
      status      out, gem.tx_status: `pointer`, `going`, and the pulses.
    Registers: none of the bus. Clock domain: sys.
    """

    def __init__(self):
        """Builds the transmit half: its registers, then its states phase
        by phase, then its flags."""
        self.read_cmd = stream.Endpoint(AXI_CMD)
        self.read_data = stream.Endpoint(AXI_READ_DATA)
        self.write_cmd = stream.Endpoint(AXI_CMD)
        self.write_data = stream.Endpoint(AXI_WRITE_DATA)
        self.write_done = stream.Endpoint(AXI_WRITE_DONE)
        self.job = stream.Endpoint(gem.job)
        self.runs = stream.Endpoint(gem.run)
        self.control = Record(gem.tx_control)
        self.status = Record(gem.tx_status)

        # IF-002: the full register stage in front of `runs`, the
        # library's ReadyFirstStage, so that the stage's `ready` that the
        # states read is a register and not a choice of two (ARCH-062).
        # What is offered into it may be taken back.
        self.run_stage = ReadyFirstStage(gem.run)
        self.comb += self.run_stage.source.connect(self.runs)

        # The words read, through the library's ReadyFirstStage: a descriptor's
        # checks start from registers and not from a selection of two
        # (ARCH-062), and `read_data`'s `ready` is a register, so that the
        # reader's count of the words it holds does not follow this half's
        # states (IF-002; ARCH-062).
        self.read_stage = ReadyFirstStage(AXI_READ_DATA)
        self.read = self.read_stage.source
        self.comb += self.read_data.connect(self.read_stage.sink)

        r = self._registers()
        self.fsm = FSM(reset_state="IDLE")
        self._first_walk(r)
        self._judge(r)
        self._second_walk(r)
        self._words(r)
        self._mark(r)
        self._ends(r)
        self._flags(r)

    def _registers(self):
        """The half's registers, the events its states set, `abort`,
        and the descriptor's fields.
        Returns them as a namespace."""
        control = self.control

        # The next frame's first descriptor, the one in work, the one
        # behind the frame; the first's control word; a buffer's address,
        # then a command's; the frame's bytes, those still to read; a
        # job's headers and segment size; a buffer's bytes and words
        # left; the descriptors counted; the flags.
        r = SimpleNamespace(
            pointer=Signal(gem.GEM_POINTER_BITS),
            scan=Signal(gem.GEM_POINTER_BITS, reset_less=True),
            after=Signal(gem.GEM_POINTER_BITS, reset_less=True),
            ctrl=Signal(net.NET_DATA_BITS, reset_less=True),
            where=Signal(gem.GEM_POINTER_BITS, reset_less=True),
            total=Signal(gem.GEM_TOTAL_BITS, reset_less=True),
            rest=Signal(gem.GEM_TOTAL_BITS, reset_less=True),
            head=Signal(gem.GEM_BUFFER_BITS, reset_less=True),
            mss=Signal(gem.GEM_BUFFER_BITS, reset_less=True),
            left=Signal(gem.GEM_BUFFER_BITS, reset_less=True),
            beats=Signal(gem.GEM_BUFFER_BITS, reset_less=True),
            number=Signal(max=gem.GEM_TX_BUFFERS_MAX + 1, reset_less=True),
            chunk=Signal(max=AXI_BURST_WORDS + 1, reset_less=True),
            skip=Signal(gem.GEM_SKIP_BITS, reset_less=True),
            **{name: Signal() for name in (
                "checksum", "final", "bad", "again", "stop", "renew", "begun", "in_work",
                "counted", "broken", "own_fcs", "refused", "thrown", "read_all")})
        self.comb += self.status.pointer.eq(r.pointer)

        # The pulses of the status record and the flags' events, set in
        # the states and registered once by _flags().
        r.pulse = {name: Signal() for name in ("sent", "used", "dropped", "bus_error")}
        for name in ("clear_again", "mark_ok", "start_work", "begin", "unbegin", "count_it",
                     "break_it"):
            setattr(r, name, Signal())

        # `abort`: transmit is disabled, or was in a clock outside IDLE, or
        # the ring was written.
        r.abort = Signal()
        self.comb += r.abort.eq(~control.enable | r.renew)

        # The descriptor's fields, by format.py's description: the word
        # read, the frame's type and no-CRC bit from the first's control
        # word, and that word marked used.
        r.word = self.read.data
        r.kind = descriptor_field(r.ctrl, gem.tx_descriptor, "type")
        r.nocrc = descriptor_field(r.ctrl, gem.tx_descriptor, "no_crc")
        r.marked = Signal(net.NET_DATA_BITS)
        self.comb += [r.marked.eq(r.ctrl),
                      descriptor_field(r.marked, gem.tx_descriptor, "used").eq(1)]
        r.bytes = descriptor_field(r.word, gem.tx_descriptor, "length")
        return r

    def _next_of(self, r, control_word):
        """The descriptor behind the one at `scan` whose control word is
        `control_word`: the ring's first after a descriptor with `wrap`."""
        return Mux(descriptor_field(control_word, gem.tx_descriptor, "wrap"),
                   Cat(Constant(0, net.NET_LANE_BITS), self.control.ring),
                   r.scan + gem.GEM_DESCRIPTOR_SIZE)

    def _first_walk(self, r):
        """IDLE, FRAME, the first walk and END: each descriptor sized and
        counted, to the one marked last (ARCH-083)."""
        fsm, data, word = self.fsm, self.read, r.word
        first, later = gem.tx_descriptor, gem.tx_descriptor_next

        # IDLE: while `abort`, the pointer is the ring's start; a start
        # begins the sending.
        fsm.act("IDLE",
            If(~r.abort & r.again, NextState("FRAME")),
        )

        # FRAME: every start before this clock is served by the read that
        # follows; the frame's setting is taken.
        fsm.act("FRAME",
            r.clear_again.eq(1),
            NextValue(r.scan, r.pointer),
            NextValue(r.number, 0),
            NextValue(r.total, 0),
            NextValue(r.mss, 0),
            NextValue(r.checksum, self.control.checksum),
            If(r.abort, NextState("IDLE")).Else(NextState("WALK")),
        )

        # Whether the descriptor is the frame's first, and whether it is the
        # 64th: registers of `number`, taken in every clock, so that the
        # count's compares and the word's checks are not one path into the
        # state (ARCH-062). `number` changes in FRAME and in WALK_CONTROL
        # alone, and WALK and WALK_ADDRESS stand between, so in WALK_CONTROL
        # the registers are `number`'s.
        is_first = Signal(reset_less=True)
        is_full = Signal(reset_less=True)
        self.sync += [
            is_first.eq(r.number == 0),
            is_full.eq(r.number == gem.GEM_TX_BUFFERS_MAX - 1),
        ]

        # WALK: a first descriptor that is used ends the sending; the 64th
        # that is not the last stops the half.
        self._descriptor("WALK", r.scan, r.bad)
        fsm.act("WALK_CONTROL",
            data.ready.eq(1),
            If(data.valid,
                If(r.bad | data.error,
                    NextState("FAULT"),
                ).Elif(is_first & descriptor_field(word, first, "used"),
                    NextState("END"),
                ).Else(
                    NextValue(r.total, r.total + r.bytes),
                    NextValue(r.number, r.number + 1),
                    NextValue(r.scan, self._next_of(r, word)),
                    If(is_first,
                        NextValue(r.ctrl, word),
                        NextValue(r.head, r.bytes),
                    ),
                    If(r.number == 1, NextValue(r.mss, descriptor_field(word, later, "mss"))),
                    If(r.abort,
                        NextState("IDLE"),
                    ).Elif(descriptor_field(word, first, "last"),
                        NextState("SIZED"),
                    ).Elif(is_full,
                        NextState("FAULT"),
                    ).Else(
                        NextState("WALK"),
                    ),
                ),
            ),
        )

        # The frame is in work from its first descriptor counted.
        self.comb += r.start_work.eq(fsm.ongoing("WALK_CONTROL") & data.valid & is_first &
                                     ~r.bad & ~data.error &
                                     ~descriptor_field(word, first, "used"))

        # END: the ring ends here; a start written meanwhile looks again.
        fsm.act("END",
            r.pulse["used"].eq(1),
            If(r.again & ~r.abort, NextState("FRAME")).Else(NextState("IDLE")),
        )

    def _judge(self, r):
        """SIZED, JUDGE and OFFER: the frame refused or offered to
        Segment."""
        fsm, job = self.fsm, self.job

        # SIZED, two clocks: the comparisons into registers, then the
        # decision. A frame (kind 0) with its own check sequence loses its
        # last 4 bytes; either frame is held to LINUX_TX_FRAME_MAX in what
        # it sends (ARCH-013), so one with its own check sequence may
        # bring 4 bytes more. A job is held to the limit by Segment.
        # `after`, the descriptor behind the frame, is where the first walk
        # ended: `scan`, taken once, here (RES-001).
        is_frame = r.kind == gem.GEM_KIND_FRAME
        to_send = Signal(gem.GEM_TOTAL_BITS)
        self.comb += to_send.eq(r.total - Mux(r.own_fcs, gem.GEM_OWN_FCS_SIZE, 0))
        fsm.act("SIZED",
            NextValue(r.after, r.scan),
            NextValue(r.own_fcs, is_frame & r.nocrc),
            NextValue(r.refused, (r.total == 0) | (is_frame & (
                (r.nocrc & (r.total < gem.GEM_OWN_FCS_FRAME_MIN_SIZE)) |
                (r.total > net.LINUX_TX_FRAME_MAX + Mux(r.nocrc, gem.GEM_OWN_FCS_SIZE, 0))))),
            NextState("JUDGE"),
        )
        fsm.act("JUDGE",
            If(r.abort,
                NextState("IDLE"),
            ).Elif(r.refused,
                r.pulse["dropped"].eq(1),
                r.count_it.eq(1),
                NextState("MARK"),
            ).Else(
                NextState("OFFER"),
            ),
        )

        # OFFER: the frame's facts to Segment, before its runs.
        self.comb += [
            job.kind.eq(r.kind),
            job.head.eq(r.head),
            job.mss.eq(r.mss),
            job.total.eq(to_send),
            job.fill.eq(r.checksum & ~r.own_fcs),
        ]
        fsm.act("OFFER",
            job.valid.eq(1),
            If(job.ready,
                r.begin.eq(1),
                NextValue(r.scan, r.pointer),
                NextValue(r.rest, r.total),
                NextState("BUFFER"),
            ).Elif(r.abort,
                NextState("OWED_JOB"),
            ),
        )

    def _second_walk(self, r):
        """BUFFER, the second walk, and EMPTY: each descriptor again, by
        the first walk's count and length; a ring that is not as found
        drops the frame (ARCH-083)."""
        fsm, data, stage = self.fsm, self.read, self.run_stage
        self._descriptor("BUFFER", r.scan, r.bad, address=r.where)

        # The buffer is the frame's last: a register, taken from `number` in
        # every clock, so that the count's compare and the buffer's checks
        # are not one path (ARCH-062). `number` changes in the first walk
        # and in BUFFER_CONTROL alone, and BUFFER and BUFFER_ADDRESS stand
        # between, so in BUFFER_CONTROL the register is `number`'s.
        last_buffer = Signal(reset_less=True)
        self.sync += last_buffer.eq(r.number == 1)
        fcs_here = r.own_fcs & last_buffer

        # The descriptor's checks against the frame, made from the word as it
        # enters the read stage, by the stage's own enable, so that they stand
        # in registers beside the word: the length's comparisons and the choice
        # of the next state, or `where`'s enable, are not one path (ARCH-062).
        # What they compare with is settled by then: `rest`, `number` and
        # `own_fcs` change in no state between a descriptor's read command and
        # its control word, which follows the address word into the stage two
        # clocks after the command at the earliest, and `last_buffer` is
        # `number`'s a clock after it. A word of the first walk loads them too,
        # unread.
        incoming = descriptor_field(self.read_stage.forward.sink.data, gem.tx_descriptor, "length")
        not_as_found = Signal(reset_less=True)
        empty = Signal(reset_less=True)
        self.sync += If(self.read_stage.forward.sink.ready,
            not_as_found.eq((incoming > r.rest) | (last_buffer & (incoming != r.rest)) |
                            (fcs_here & (incoming < gem.GEM_OWN_FCS_SIZE))),
            empty.eq(incoming == Mux(fcs_here, gem.GEM_OWN_FCS_SIZE, 0)),
        )

        # The buffer's bytes to send: its own check sequence left out of
        # the frame's last. One subtraction, which the bytes left and the
        # words take; `empty` is whether it is 0.
        to_read = Signal(gem.GEM_BUFFER_BITS)
        lanes = r.where[:net.NET_LANE_BITS]
        self.comb += to_read.eq(r.bytes - Mux(fcs_here, gem.GEM_OWN_FCS_SIZE, 0))
        fsm.act("BUFFER_CONTROL",
            data.ready.eq(1),
            If(data.valid,
                If(r.bad | data.error,
                    NextState("FAULT"),
                ).Elif(r.abort | not_as_found,
                    NextState("CUT"),
                ).Else(
                    NextValue(r.left, to_read),
                    NextValue(r.skip, lanes),
                    NextValue(r.beats, (lanes + to_read + 3) >> 2),
                    NextValue(r.where, Cat(Constant(0, net.NET_LANE_BITS), r.where[net.NET_LANE_BITS:])),
                    NextValue(r.final, last_buffer),
                    NextValue(r.number, r.number - 1),
                    NextValue(r.rest, r.rest - r.bytes),
                    NextValue(r.scan, self._next_of(r, r.word)),
                    If(empty,
                        NextState("EMPTY"),
                    ).Else(
                        NextState("BURST"),
                    ),
                ),
            ),
        )

        # EMPTY: a buffer without a byte; the frame's last ends it with a
        # run of no byte.
        fsm.act("EMPTY",
            If(~r.final,
                NextState("BUFFER"),
            ).Else(
                stage.sink.valid.eq(1),
                stage.sink.last.eq(1),
                If(stage.sink.ready,
                    r.unbegin.eq(1),
                    NextState("MARK"),
                ).Elif(r.abort,
                    NextState("CUT"),
                ),
            ),
        )

    def _words(self, r):
        """BURST, WORDS and RUN_END: a buffer read in runs, each word into
        the stage as a run of bytes; where the frame goes on is chosen in
        the clock after a run's last word, from registers, so that the
        word's handshake and the choice among five states are not one
        path (ARCH-062)."""
        fsm, data, stage = self.fsm, self.read, self.run_stage

        # BURST: a run of the buffer, to the next 64-byte boundary at most.
        run_words = Signal(max=AXI_BURST_WORDS + 1)
        self.comb += run_words.eq(burst_words(r.where, r.beats))
        fsm.act("BURST",
            self.read_cmd.valid.eq(1),
            self.read_cmd.address.eq(r.where),
            self.read_cmd.words.eq(run_words),
            If(self.read_cmd.ready,
                NextValue(r.chunk, run_words),
                NextValue(r.bad, 0),
                NextState("WORDS"),
            ),
        )

        # WORDS: each word read into the stage as a run; with `abort` the run's
        # words are thrown away, so that it ends although the stage is held.
        # `takes`, whether a word offered is taken, is made from registers
        # alone (`abort`'s and the stage's), not from `data.ready`, which the
        # other states drive too: so the word's handshake and the choice of the
        # next state are not one path through every state's `ready` (ARCH-062).
        count = Signal(gem.GEM_COUNT_BITS)
        room = Signal(gem.GEM_COUNT_BITS)
        tainted = Signal()
        takes = Signal()
        self.comb += [
            room.eq(net.NET_WORD_SIZE - r.skip),
            count.eq(Mux(r.left < room, r.left, room)),
            tainted.eq(r.bad | data.error),
            takes.eq(r.abort | stage.sink.ready),
        ]
        taken = Signal()
        fsm.act("WORDS",
            stage.sink.valid.eq(data.valid & ~r.abort),
            stage.sink.data.eq(r.word),
            stage.sink.skip.eq(r.skip),
            stage.sink.count.eq(count),
            stage.sink.error.eq(data.error),
            stage.sink.last.eq(r.final & (r.left <= room) & ~tainted),
            data.ready.eq(takes),
            taken.eq(data.valid & takes),
            If(taken,
                NextValue(r.bad, tainted),
                NextValue(r.thrown, r.abort),
                NextValue(r.skip, 0),
                NextValue(r.left, r.left - count),
                NextValue(r.where, r.where + net.NET_WORD_SIZE),
                NextValue(r.beats, r.beats - 1),
                NextValue(r.read_all, r.beats == 1),
                NextValue(r.chunk, r.chunk - 1),
                If(r.chunk == 1, NextState("RUN_END")),
            ),
        )

        # RUN_END: the run's words are taken; `bad`, `beats` and the rest are
        # registers now, `beats` already the words left after it, `read_all`
        # whether that is none, compared as the last word was taken, so that
        # the comparison of 14 bits and the choice among five states are not
        # one path (ARCH-062), and `thrown` whether its last word was thrown
        # away for `abort`. A frame whose last word went into the stage is
        # whole: MARK, which tests `abort` itself, comes before a cut, so that
        # an `abort` in this clock owes no second end; one whose last word was
        # thrown away is cut and owes its end.
        fsm.act("RUN_END",
            If(r.bad,
                NextState("FAULT"),
            ).Elif(r.final & r.read_all & ~r.thrown,
                r.unbegin.eq(1),
                NextState("MARK"),
            ).Elif(r.abort,
                NextState("CUT"),
            ).Elif(~r.read_all,
                NextState("BURST"),
            ).Else(
                NextState("BUFFER"),
            ),
        )

    def _mark(self, r):
        """MARK: the first descriptor's control word with `used`, at
        `pointer` + 4, which does not move while the command is offered;
        then the next frame, or the stop."""
        fsm = self.fsm
        fsm.act("MARK",
            If(r.abort,
                NextState("IDLE"),
            ).Else(
                NextValue(r.where, r.pointer + gem.GEM_CONTROL_WORD * net.NET_WORD_SIZE),
                NextState("MARK_WORD"),
            ),
        )
        one_word(fsm, "MARK_WORD", self.write_cmd, self.write_data, r.where, r.marked)
        self.comb += self.write_done.ready.eq(fsm.ongoing("MARK_WORD_DONE"))
        fsm.act("MARK_WORD_DONE",
            If(self.write_done.valid,
                If(self.write_done.error,
                    NextState("FAULT"),
                ).Else(
                    r.pulse["sent"].eq(1),
                    r.mark_ok.eq(1),
                    If(r.stop, NextState("IDLE")).Else(NextState("FRAME")),
                ),
            ),
        )

    def _ends(self, r):
        """FAULT, CUT, OWED_JOB, OWED and STOPPED: a frame that cannot be
        completed is ended; what a given-up frame owes Segment is given
        ("Disabled means at once")."""
        fsm, sink = self.fsm, self.run_stage.sink

        # FAULT: every error of the port; the half stops after the frame
        # is ended.
        fsm.act("FAULT",
            r.pulse["bus_error"].eq(1),
            r.break_it.eq(1),
            NextState("CUT"),
        )

        # CUT: a frame that cannot be completed; one more run with `last`,
        # `error` and no byte if a run of it was begun. Then the stop, or,
        # a frame merely not as found, dropped, counted and marked.
        ending = [sink.valid.eq(1), sink.last.eq(1), sink.error.eq(1)]
        settled = [
            If(r.broken,
                NextState("STOPPED"),
            ).Else(
                r.pulse["dropped"].eq(1),
                r.count_it.eq(1),
                NextState("MARK"),
            ),
        ]
        fsm.act("CUT",
            If(r.abort,
                NextState("OWED"),
            ).Elif(r.begun,
                *ending,
                If(sink.ready, r.unbegin.eq(1), *settled),
            ).Else(
                *settled,
            ),
        )

        # OWED_JOB, OWED: what a given-up frame still owes Segment, while
        # `going` is low and the pointer is the ring's start.
        fsm.act("OWED_JOB",
            self.job.valid.eq(1),
            If(self.job.ready, r.begin.eq(1), NextState("OWED")),
        )
        fsm.act("OWED",
            If(r.begun,
                *ending,
                If(sink.ready, r.unbegin.eq(1), NextState("IDLE")),
            ).Else(
                NextState("IDLE"),
            ),
        )

        # STOPPED: nothing until `abort`.
        fsm.act("STOPPED", If(r.abort, NextState("IDLE")))

    def _flags(self, r):
        """The flags, the commands, the pointer and the status record,
        each a register of its own, the later line winning."""
        fsm, control, status = self.fsm, self.control, self.status
        quiet, was_quiet = Signal(), Signal(reset=1)
        self.comb += quiet.eq(Cat(*(fsm.ongoing(state) for state in TX_QUIET)) != 0)
        idle = fsm.ongoing("IDLE")
        owing = fsm.ongoing("OWED_JOB") | fsm.ongoing("OWED")
        edge = quiet & ~was_quiet
        ring = Cat(Constant(0, net.NET_LANE_BITS), control.ring)
        self.sync += [
            was_quiet.eq(quiet),
            If(r.clear_again, r.again.eq(0)),
            If(control.start, r.again.eq(1), r.stop.eq(0)),
            If(control.halt, r.again.eq(0), r.stop.eq(1)),
            If(~control.enable, r.again.eq(0), r.stop.eq(0)),
            If(idle, r.renew.eq(0)).Elif(control.ring_set | ~control.enable, r.renew.eq(1)),
            If(r.begin, r.begun.eq(1)),
            If(r.unbegin, r.begun.eq(0)),
            If(r.start_work, r.in_work.eq(1)),
            If(r.count_it, r.counted.eq(1)),
            If(r.mark_ok | edge, r.in_work.eq(0), r.counted.eq(0)),
            If(r.break_it, r.broken.eq(1)),
            If(idle, r.broken.eq(0)),
            If(r.mark_ok & ~r.renew, r.pointer.eq(r.after)),
            If((idle & r.abort) | owing, r.pointer.eq(ring)),
            If(control.ring_set, r.pointer.eq(ring)),
        ]

        # The status record: `going`, and a pulse a clock after each event;
        # `fault` on the edge into a quiet state from a frame in work that
        # is not counted otherwise: one frame, one count.
        self.sync += [
            status.going.eq(~quiet),
            status.fault.eq(edge & r.in_work & ~r.counted),
            *[getattr(status, name).eq(now) for name, now in r.pulse.items()],
        ]

    def _descriptor(self, name, scan, bad, address=None):
        """The states `name` and `name`_ADDRESS of a descriptor's read:
        the command of two words at `scan`, then its address word, kept in
        `address` if given; `bad` keeps whether it came with `error`. The
        caller acts `name`_CONTROL on the control word."""
        self.fsm.act(name,
            self.read_cmd.valid.eq(1),
            self.read_cmd.address.eq(scan),
            self.read_cmd.words.eq(gem.GEM_DESCRIPTOR_WORDS),
            If(self.read_cmd.ready, NextState(name + "_ADDRESS")),
        )
        self.fsm.act(name + "_ADDRESS",
            self.read.ready.eq(1),
            If(self.read.valid,
                NextValue(bad, self.read.error),
                *([NextValue(address, self.read.data)] if address is not None else []),
                NextState(name + "_CONTROL"),
            ),
        )
