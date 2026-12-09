#
# unwrap.py: Unwrap, a claimed frame's payload to its slot's user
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
# The Unwrap: each whole claimed frame, from the receive store or from Linux on
# the board, gives its payload to its slot's user if it is sound and from the
# slot's one remote (REQ-NET-006), and is forgotten otherwise, with one event
# for its outcome (LOSS-001). In this order: the join, the wire's frame first
# (ARCH-082); a full stage; LiteX's Depacketizer with the 42 bytes of headers;
# the verdict, made from registers into a forward stage; a FrameGate by the
# verdict; the trim to the UDP length; the choice by slot; a full stage a
# receiving slot.
#
# A frame's outcome is counted in the clock its first payload word enters
# the verdict's stage, with the verdict's facts: two outcomes are then at
# least 11 clocks apart, the next frame's headers, whatever a user holds.
# An admitted payload is then delivered, to its user or to nobody. A frame
# of 42 bytes, which has no payload word and no verdict, is counted with
# its last word.

from migen import Array, Cat, If, Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import packet, stream

from bitqan.common.burst_arbiter import BurstArbiter
from bitqan.common.frame_gate import FrameGate
from bitqan.common.frame_queue import last_be
from bitqan.net.frame import (NET_ETH_HEADER_SIZE, NET_IP_BITS, NET_LANE_BITS, NET_LENGTH_BITS,
                              NET_PORT_BITS, NET_SLOT_BITS, NET_SLOT_COUNT, NET_WORD_SIZE, frame,
                              slot_entry)
from bitqan.slots.headers import SLOT_UDP_HEADER_SIZE, SLOT_UDP_HEADERS_SIZE, slot_header
from bitqan.slots.layouts import (SLOT_COUNT_BITS, SLOT_PLACE_BITS, SLOT_RX_BYTES, SLOT_RX_DROPPED,
                                  SLOT_RX_FILTERED, SLOT_RX_FRAMES, event_index, slot_rx,
                                  slots_claimed, slots_event, slots_event_sum, slots_headed,
                                  slots_payload, slots_values_rx)
from bitqan.slots.roles import SLOT_RECEIVERS

# What a frame's bytes hold beyond its UDP datagram: Ethernet's and IPv4's
# headers, 34; `fits` is the frame's length less these.
SLOT_OUTSIDE_UDP_SIZE = NET_ETH_HEADER_SIZE + SLOT_UDP_HEADERS_SIZE - SLOT_UDP_HEADER_SIZE



class Unwrap(LiteXModule):
    """Claimed frames to their slots' users as payloads.

    Streams:
      wire    sink, net.frame, whole: from the receive store; may be held.
      local   sink, net.frame, whole: local_rx, a frame from Linux for a
              slot; may be held.
      rx      dict of receiving slot to its source, slot_rx, whole: a
              payload, `length` with every word. Registered.
      event   source, slots_event: the bank's input `rx`, a frame's one
              outcome (rx_frames, rx_filtered or rx_dropped). Registers.
      bytes   source, slots_event_sum: the input `rx_bytes`, a delivered
              payload's length. Registers.
    Records:
      values_rx  in, slots_values_rx, from SlotRegisters.
    Registers: none. Clock domain: sys.
    """

    def __init__(self):
        """Builds the Unwrap."""
        self.wire = stream.Endpoint(frame)
        self.local = stream.Endpoint(frame)
        self.event = stream.Endpoint(slots_event)
        self.bytes = stream.Endpoint(slots_event_sum)
        self.values_rx = Record(slots_values_rx)

        # 1, 2: the join, the wire's frame first (ARCH-082), and the
        # full stage that registers both sinks' `ready`.
        self.join = BurstArbiter(frame, burst_bits=1, linger=0)
        self.stage = stream.Buffer(slots_claimed, pipe_valid=True, pipe_ready=True)
        self.comb += [
            self.wire.connect(self.join.sinks[0]),
            self.local.connect(self.join.sinks[1]),
            self.join.bursts[0].eq(1),
            self.join.bursts[1].eq(0),
            self.join.source.connect(self.stage.sink, omit={"error", "csum", "fill"}),
        ]

        # 3: the headers off.
        self.depacketizer = packet.Depacketizer(slots_claimed, slots_headed, slot_header)
        self.comb += self.stage.source.connect(self.depacketizer.sink,
                                               omit={"length", "slot"})

        # The frame's own values, taken once with its first word.
        held = self._frame_values()

        # 4, 5: the verdict into a forward stage, the gate by it.
        self.verdict = stream.Buffer(slots_payload, pipe_valid=True)
        self.admit = FrameGate(slots_payload)
        self._verdict(held)
        self.comb += [
            self.verdict.source.connect(self.admit.sink),
            self.admit.allow.eq(self.verdict.source.sound & self.verdict.source.known),
        ]

        # 6, 7, 8: the trim, the choice by slot, a stage a receiving slot.
        trimmed = self._trim()
        self.outs = {n: stream.Buffer(slot_rx, pipe_valid=True, pipe_ready=True)
                     for n in SLOT_RECEIVERS}
        for n, out in self.outs.items():
            setattr(self.submodules, f"out{n}", out)
        self.rx = {n: out.source for n, out in self.outs.items()}
        self.dispatcher = packet.Dispatcher(trimmed, [out.sink for out in self.outs.values()],
                                            one_hot=True, omit={"slot", "sound", "known", "last_word"})
        self.comb += self.dispatcher.sel.eq(Cat(*[trimmed.slot == n for n in SLOT_RECEIVERS]))

        # The events.
        self._events(held)

    def _frame_values(self):
        """The frame's registers, taken in the clock its first word is
        taken by the Depacketizer and kept to its last: its slot, its
        slot's remote, `limit` (max_payload + 8) and `fits` (the frame's
        length less 34). Returns them as a dict."""
        source = self.stage.source
        first = Signal(reset=1)
        held = dict(slot=Signal(NET_SLOT_BITS, reset_less=True),
                    remote_ip=Signal(NET_IP_BITS, reset_less=True),
                    remote_port=Signal(NET_PORT_BITS, reset_less=True),
                    limit=Signal(NET_LENGTH_BITS + 1, reset_less=True),
                    fits=Signal(NET_LENGTH_BITS, reset_less=True))

        # The slot's values, chosen among eight, in this clock and no other
        # (REG-001).
        values = [slot_entry(self.values_rx, n) for n in range(NET_SLOT_COUNT)]
        remote_ip = Array(v.remote_ip for v in values)[source.slot]
        remote_port = Array(v.remote_port for v in values)[source.slot]
        max_payload = Array(v.max_payload for v in values)[source.slot]
        taken = source.valid & source.ready
        self.sync += [
            If(taken, first.eq(source.last)),
            If(taken & first,
                held["slot"].eq(source.slot),
                held["remote_ip"].eq(remote_ip),
                held["remote_port"].eq(remote_port),
                held["limit"].eq(max_payload + SLOT_UDP_HEADER_SIZE),
                held["fits"].eq(source.length - SLOT_OUTSIDE_UDP_SIZE),
            ),
        ]
        return held

    def _verdict(self, held):
        """Makes a payload's facts from the Depacketizer's header and the
        frame's registers, in front of the verdict's forward stage."""
        source = self.depacketizer.source
        sink = self.verdict.sink
        udp_length = source.udp_length
        self.comb += [
            source.connect(sink, keep={"valid", "ready", "last", "data", "be"}),
            sink.length.eq(udp_length - SLOT_UDP_HEADER_SIZE),
            sink.last_word.eq((udp_length - SLOT_UDP_HEADER_SIZE - 1)[NET_LANE_BITS:]),
            sink.slot.eq(held["slot"]),
            # Sound: a payload, within the slot's limit, inside its frame.
            sink.sound.eq((udp_length > SLOT_UDP_HEADER_SIZE) & (udp_length <= held["limit"]) &
                          (udp_length <= held["fits"])),
            # Known: from the slot's one remote, address and port
            # (REQ-NET-006); a remote that is not set knows nobody.
            sink.known.eq((held["remote_ip"] != 0) & (held["remote_port"] != 0) &
                          (source.ip_sender_ip == held["remote_ip"]) &
                          (source.udp_src_port == held["remote_port"])),
        ]

    def _trim(self):
        """Cuts an admitted payload to `length`: its words up to the one
        that holds the last byte, that one marked last with `be` from
        `length`; the frame's words behind it, its padding, taken and
        dropped. Returns the trimmed stream, of slots_payload."""
        trimmed = stream.Endpoint(slots_payload)
        source = self.admit.source
        place = Signal(SLOT_PLACE_BITS)
        swallow = Signal()

        # The payload's length and its last word as the verdict's stage holds
        # them, registers at `admit`'s sink, and not as `admit` passes them,
        # through its decision: the word passes only where the two are the
        # same, and the decision, the length's comparison and the way's choice
        # are not one path (ARCH-062). The last word is made in front of the
        # stage, so that no subtraction stands in front of the comparison
        # either.
        length = self.verdict.source.length
        at_end = Signal()
        self.comb += at_end.eq(place == self.verdict.source.last_word)

        # Pass: the word, the last at `length`; Swallow: the rest dropped.
        self.comb += If(swallow,
            source.ready.eq(1),
        ).Else(
            source.connect(trimmed, omit={"last", "be"}),
            trimmed.last.eq(at_end | source.last),
            trimmed.be.eq(last_be(length, at_end, NET_WORD_SIZE)),
        )
        self.sync += If(source.valid & source.ready,
            If(swallow,
                If(source.last, swallow.eq(0)),
            ).Elif(trimmed.last,
                place.eq(0),
                swallow.eq(~source.last),
            ).Else(
                place.eq(place + 1),
            ),
        )
        return trimmed

    def _events(self, held):
        """A frame's outcome when its first payload word enters the verdict,
        and the outcome of a frame of 42 bytes at its last word; both from
        registers."""
        # The verdict's first word: the facts as they enter the stage.
        sink = self.verdict.sink
        first = Signal(reset=1)
        entered = Signal()
        self.comb += entered.eq(sink.valid & sink.ready & first)
        self.sync += If(sink.valid & sink.ready, first.eq(sink.last))

        # A frame that ends with its headers: no payload word, not sound.
        stage = self.stage.source
        empty = Signal()
        self.comb += empty.eq(stage.valid & stage.ready & stage.last &
                              (held["fits"] <= SLOT_UDP_HEADER_SIZE))

        # The outcome: not sound before not known; a delivered payload's
        # bytes beside it.
        outcome = Signal(SLOT_COUNT_BITS)
        self.comb += outcome.eq(Mux(~sink.sound, SLOT_RX_DROPPED,
                                    Mux(~sink.known, SLOT_RX_FILTERED, SLOT_RX_FRAMES)))
        self.sync += [
            self.event.valid.eq(entered | empty),
            If(entered,
                self.event.index.eq(Cat(outcome, sink.slot)),
            ).Else(
                self.event.index.eq(event_index(held["slot"], SLOT_RX_DROPPED)),
            ),
            self.bytes.valid.eq(entered & sink.sound & sink.known),
            self.bytes.index.eq(event_index(sink.slot, SLOT_RX_BYTES)),
            self.bytes.amount.eq(sink.length),
        ]
        self.comb += self.event.amount.eq(1)
