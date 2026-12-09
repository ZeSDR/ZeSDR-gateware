#
# rx_dma.py: RxDma, a frame into the receive ring's next buffer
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
# Linux's MAC's RxDma (REQ-NET-007): writes a whole frame into the buffer of
# the receive ring's next descriptor, then marks the descriptor, as the
# driver's gem_rx and gem_rx_refill expect. One buffer holds one frame whole,
# the receive buffer offset's bytes in front of it, written by the strobes of
# the Pack's words so that nothing in front of the frame or behind it is
# written. Each side writes last what hands the descriptor over: the frame's
# words, the control word, then the address word with `used`.
#
# The block cuts its runs, at most 16 words to a 64-byte boundary
# (burst_words()), and looks at `abort` where a run ends: a run that was
# commanded gets all its words; a disabled receive or a new ring gives the
# frame in work up at once ("Disabled means at once").

from types import SimpleNamespace

from migen import Cat, Constant, If, Mux, Record, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.axi_bursts import (AXI_BURST_WORDS, AXI_CMD, AXI_READ_DATA, AXI_WRITE_DATA, AXI_WRITE_DONE,
                                      burst_words)
from bitqan.gem import layouts as gem
from bitqan.gem.layouts import descriptor_field, one_word
from bitqan.gem.pack import Pack
from bitqan.net import frame as net


def word_address(words):
    """A byte address of 32 bits from an address in words."""
    return Cat(Constant(0, net.NET_LANE_BITS), words)


class RxDma(LiteXModule):
    """Writes a frame into the buffer of the receive ring's next
    descriptor and marks the descriptor.

    Streams, all in sys:
      sink        net.frame, whole, facts `length` and `csum` with every
                  word: RxJoin's source; held for as long as the port
                  takes.
      read_cmd    AXI_CMD, to HP0's reader: one word, a descriptor's
                  address word.
      read_data   AXI_READ_DATA, from it: never held.
      write_cmd   AXI_CMD, to HP0's writer: a run of 1 to 16 words.
      write_data  AXI_WRITE_DATA, to it: the run's words with their
                  strobes.
      write_done  AXI_WRITE_DONE, from it: a run's answer; never held.
    Records:
      control     in, gem.rx_control: `enable`, read in every clock; the
                  others taken with a frame, in HEAD; `ring`, `ring_set`.
      status      out, gem.rx_status: `pointer`, and the pulses.
    Registers: none of the bus. Clock domain: sys.
    """

    def __init__(self):
        """Builds the receive half: its registers, then its states phase
        by phase, then its flags."""
        self.sink = stream.Endpoint(net.frame)
        self.read_cmd = stream.Endpoint(AXI_CMD)
        self.read_data = stream.Endpoint(AXI_READ_DATA)
        self.write_cmd = stream.Endpoint(AXI_CMD)
        self.write_data = stream.Endpoint(AXI_WRITE_DATA)
        self.write_done = stream.Endpoint(AXI_WRITE_DONE)
        self.control = Record(gem.rx_control)
        self.status = Record(gem.rx_status)
        self.pack = Pack()

        r = self._registers()
        self.fsm = FSM(reset_state="IDLE")
        self._look(r)
        self._frame(r)
        self._hand_over(r)
        self._ends(r)
        self._flags(r)

    def _registers(self):
        """The registers of a frame in work, `abort`, the words written
        and the pulses. Returns them as a namespace."""
        # The descriptor the next frame looks at, the address word read,
        # the next command's address in words, the words of the frame and
        # of the run still to write, the frame's facts and settings.
        r = SimpleNamespace(
            pointer=Signal(gem.GEM_POINTER_BITS, name="pointer"),
            descriptor=Signal(net.NET_DATA_BITS, reset_less=True, name="descriptor"),
            address=Signal(gem.GEM_RING_BITS, reset_less=True, name="address"),
            beats=Signal(gem.GEM_BUFFER_BITS, reset_less=True, name="beats"),
            chunk=Signal(max=AXI_BURST_WORDS + 1, reset_less=True, name="chunk"),
            length=Signal(gem.GEM_BUFFER_BITS, reset_less=True, name="length"),
            csum=Signal(net.NET_CSUM_BITS, reset_less=True, name="csum"),
            offset=Signal(gem.GEM_OFFSET_BITS, reset_less=True, name="offset"),
            **{name: Signal(name=name) for name in ("fed", "first", "off", "moved", "advance")})
        self.comb += self.status.pointer.eq(r.pointer)

        # `abort`: no further run may start for the frame in work: receive
        # is disabled, or was since HEAD, or the ring was written since
        # HEAD, HEAD's own clock included.
        r.abort = Signal()
        self.comb += r.abort.eq(~self.control.enable | r.off | r.moved)

        # The words written: the control word; the address word with
        # `used`.
        desc = gem.rx_descriptor
        r.control_word = Signal(net.NET_DATA_BITS)
        r.marked = Signal(net.NET_DATA_BITS)
        self.comb += [
            descriptor_field(r.control_word, desc, "length").eq(r.length),
            descriptor_field(r.control_word, desc, "start").eq(1),
            descriptor_field(r.control_word, desc, "end").eq(1),
            descriptor_field(r.control_word, desc, "csum").eq(r.csum),
            r.marked.eq(r.descriptor),
            descriptor_field(r.marked, desc, "used").eq(1),
        ]

        # The pulses of the status record, each a register a clock after
        # the state that makes it.
        r.pulses = {name: Signal() for name in ("received", "used", "too_long", "disabled",
                                                "fault")}
        self.sync += [getattr(self.status, name).eq(now) for name, now in r.pulses.items()]
        return r

    def _look(self, r):
        """IDLE, HEAD, LOOK and SEEN: a frame's facts taken, and its
        descriptor's address word read."""
        fsm, sink, control = self.fsm, self.sink, self.control

        # Whether the offered frame is longer than `room`, a register made in
        # every clock: HEAD reads the comparison of IDLE's clock, whose word
        # the sink holds, as IDLE takes nothing (ARCH-062).
        longer = Signal(reset_less=True, name="longer")
        self.sync += longer.eq(sink.length > control.room)

        # IDLE: a frame's first word is offered.
        fsm.act("IDLE", If(sink.valid, NextState("HEAD")))

        # HEAD: what belongs to the frame is taken, once (REG-001): its
        # checksum status (csum 1 is taken as 0), the offset, the address
        # of its descriptor. Then disabled, too long, or on.
        fsm.act("HEAD",
            NextValue(r.csum, Mux(control.checksum & sink.csum[1], sink.csum, 0)),
            NextValue(r.offset, control.offset),
            NextValue(r.address, r.pointer[net.NET_LANE_BITS:]),
            NextValue(r.length, sink.length),
            If(~control.enable,
                r.pulses["disabled"].eq(1),
                NextState("DROP"),
            ).Elif(longer,
                r.pulses["too_long"].eq(1),
                NextState("DROP"),
            ).Else(
                NextState("LOOK"),
            ),
        )

        # LOOK, SEEN: the descriptor's address word. An error stops the
        # half; a used descriptor drops the frame and the pointer stays.
        fsm.act("LOOK",
            self.read_cmd.valid.eq(1),
            self.read_cmd.address.eq(word_address(r.address)),
            self.read_cmd.words.eq(gem.GEM_ONE_WORD),
            If(self.read_cmd.ready, NextState("SEEN")),
        )
        self.comb += self.read_data.ready.eq(fsm.ongoing("SEEN"))
        word = self.read_data.data
        desc = gem.rx_descriptor
        # The descriptor's facts are taken with its word, whatever the state
        # goes to: no state but OFFSET reads them before HEAD takes the next
        # frame's, so the error, `abort` and `used` choose the state alone
        # (ARCH-062).
        fsm.act("SEEN",
            If(self.read_data.valid,
                NextValue(r.descriptor, word),
                NextValue(r.address, descriptor_field(word, desc, "address")),
                NextValue(r.beats, (r.offset + r.length + 3) >> 2),
                NextValue(r.first, 1),
                If(self.read_data.error,
                    NextState("FAULT"),
                ).Elif(r.abort,
                    NextState("GIVE_UP"),
                ).Elif(descriptor_field(word, desc, "used"),
                    r.pulses["used"].eq(1),
                    NextState("DROP"),
                ).Else(
                    NextState("OFFSET"),
                ),
            ),
        )

    def _frame(self, r):
        """OFFSET, BURST, WORDS and ANSWER: the offset's bytes and the
        frame's words through the Pack into the buffer, in runs."""
        fsm, sink, pack = self.fsm, self.sink, self.pack

        # OFFSET: the offset's bytes of 0 into the Pack, in front of the
        # frame.
        fsm.act("OFFSET",
            If(r.offset == 0,
                NextState("BURST"),
            ).Else(
                pack.sink.valid.eq(1),
                pack.sink.count.eq(r.offset),
                If(pack.sink.ready, NextState("BURST")),
            ),
        )

        # BURST: a run to the next 64-byte boundary at most.
        run = Signal(max=AXI_BURST_WORDS + 1)
        self.comb += run.eq(burst_words(word_address(r.address), r.beats))
        fsm.act("BURST",
            self.write_cmd.valid.eq(1),
            self.write_cmd.address.eq(word_address(r.address)),
            self.write_cmd.words.eq(run),
            If(self.write_cmd.ready,
                NextValue(r.chunk, run),
                NextState("WORDS"),
            ),
        )

        # WORDS: the frame's words into the Pack as runs of their bytes
        # until its last is in, and the Pack's words out as the run's, the
        # offset's lanes cleared in the frame's first.
        feeding = Signal()
        self.comb += [
            feeding.eq(fsm.ongoing("WORDS") & ~r.fed),
            If(feeding,
                pack.sink.valid.eq(sink.valid),
                pack.sink.data.eq(sink.data),
                pack.sink.count.eq(stream.byte_count(sink.be)),
                pack.sink.last.eq(sink.last),
                sink.ready.eq(pack.sink.ready),
            ),
        ]
        self.sync += If(feeding & sink.valid & sink.ready & sink.last, r.fed.eq(1))
        offset_lanes = Signal(net.NET_WORD_SIZE)
        self.comb += offset_lanes.eq(Mux(r.first, (1 << r.offset) - 1, 0))
        fsm.act("WORDS",
            self.write_data.valid.eq(pack.source.valid),
            self.write_data.data.eq(pack.source.data),
            self.write_data.be.eq(pack.source.be & ~offset_lanes),
            pack.source.ready.eq(self.write_data.ready),
            If(pack.source.valid & self.write_data.ready,
                NextValue(r.chunk, r.chunk - 1),
                NextValue(r.beats, r.beats - 1),
                NextValue(r.address, r.address + 1),
                NextValue(r.first, 0),
                If(r.chunk == 1, NextState("ANSWER")),
            ),
        )

        # ANSWER: the run's answer; then the next run, or the control word.
        # The control word's address is taken with the last run's answer
        # whatever the state goes to, as in SEEN.
        fsm.act("ANSWER",
            If(self.write_done.valid,
                If(r.beats == 0,
                    NextValue(r.address, r.pointer[net.NET_LANE_BITS:] + gem.GEM_CONTROL_WORD),
                ),
                If(self.write_done.error,
                    NextState("FAULT"),
                ).Elif(r.abort,
                    NextState("GIVE_UP"),
                ).Elif(r.beats == 0,
                    NextState("CONTROL"),
                ).Else(
                    NextState("BURST"),
                ),
            ),
        )

    def _hand_over(self, r):
        """CONTROL, then ADDRESS: a run of one word each, the command, the
        word, the answer. Only after the address word the driver sees the
        frame; then the pointer moves on (`advance`), unless the ring was
        written meanwhile."""
        fsm, done = self.fsm, self.write_done
        self.comb += done.ready.eq(
            fsm.ongoing("ANSWER") | fsm.ongoing("CONTROL_DONE") | fsm.ongoing("ADDRESS_DONE"))
        one_word(fsm, "CONTROL", self.write_cmd, self.write_data, word_address(r.address),
                 r.control_word)
        fsm.act("CONTROL_DONE",
            If(done.valid,
                NextValue(r.address, r.pointer[net.NET_LANE_BITS:]),
                If(done.error,
                    NextState("FAULT"),
                ).Elif(r.abort,
                    NextState("GIVE_UP"),
                ).Else(
                    NextState("ADDRESS"),
                ),
            ),
        )
        one_word(fsm, "ADDRESS", self.write_cmd, self.write_data, word_address(r.address),
                 r.marked)
        fsm.act("ADDRESS_DONE",
            If(done.valid,
                If(done.error,
                    NextState("FAULT"),
                ).Else(
                    r.pulses["received"].eq(1),
                    r.advance.eq(~r.moved),
                    NextState("IDLE"),
                ),
            ),
        )

    def _ends(self, r):
        """DROP, GIVE_UP, FAULT, STOPPED, LEAVE and CLEAR: a frame dropped
        or given up, counted once, and what the Pack holds of it ended."""
        fsm, sink, pack = self.fsm, self.sink, self.pack

        # DROP: the frame's words taken to its last.
        fsm.act("DROP",
            sink.ready.eq(1),
            If(sink.valid & sink.last, NextState("IDLE")),
        )

        # GIVE_UP, FAULT, STOPPED: the frame is given up, counted once;
        # after an error nothing until receive is disabled.
        fsm.act("GIVE_UP", r.pulses["disabled"].eq(1), NextState("LEAVE"))
        fsm.act("FAULT", r.pulses["fault"].eq(1), NextState("STOPPED"))
        fsm.act("STOPPED", If(~self.control.enable, NextState("LEAVE")))

        # LEAVE, CLEAR: a run with `last`, `error` and no byte ends what the
        # Pack holds; its words are thrown away, and the frame's words not
        # yet fed are taken to its last.
        fsm.act("LEAVE",
            pack.source.ready.eq(1),
            pack.sink.valid.eq(1),
            pack.sink.last.eq(1),
            pack.sink.error.eq(1),
            If(pack.sink.ready, NextState("CLEAR")),
        )
        fsm.act("CLEAR",
            pack.source.ready.eq(1),
            sink.ready.eq(~r.fed),
            If(sink.valid & ~r.fed & sink.last, NextValue(r.fed, 1)),
            If(pack.idle & r.fed, NextState("IDLE")),
        )

    def _flags(self, r):
        """The flags of the frame in work, cleared in HEAD; the pointer:
        moved on after a frame, to the ring's first after a descriptor
        with `wrap`, and set by a new ring whatever else happens."""
        control = self.control
        head = self.fsm.ongoing("HEAD")
        self.sync += [
            If(head,
                r.fed.eq(0),
                r.off.eq(0),
                r.moved.eq(control.ring_set),
            ).Else(
                r.off.eq(r.off | ~control.enable),
                r.moved.eq(r.moved | control.ring_set),
            ),
            If(r.advance,
                r.pointer.eq(Mux(descriptor_field(r.descriptor, gem.rx_descriptor, "wrap"),
                                 word_address(control.ring),
                                 r.pointer + gem.GEM_DESCRIPTOR_SIZE)),
            ),
            If(control.ring_set, r.pointer.eq(word_address(control.ring))),
        ]
