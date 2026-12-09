#
# wrap.py: Wrap, a user's payload out as one frame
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
# The Wrap: each user's payload leaves as one frame, with the 42 bytes of
# headers and both checksums made from the slot's values taken once (REG-001,
# ARCH-014), to the wire or to Linux on the board (ARCH-015), or is refused
# whole and counted (LOSS-001). In this order: LiteX's round robin over whole
# payloads (ARCH-018); a full stage, `collect`; the header maker, which holds a
# payload's first word there for six clocks while it fills the frame's
# registers; a gate that holds; a FrameGate by the maker's verdict; a full
# stage, `words`, so that neither the Packetizer's `ready` and the gates' and
# the maker's handshake, nor the gates and the Packetizer, the way and the
# events, are one path (ARCH-062, ARCH-075); LiteX's Packetizer; the way; a
# full stage for each way.
#
# The maker does one one's-complement addition a clock on each of two
# adders, `x` for the IPv4 header's sum and `y` for UDP's, each the
# library's ones_add(), whose carry is chosen and not added a second time
# (ARCH-062), in the six clocks behind the frame before (ARCH-075). The
# slot's `set` and `max_payload` are taken with its other values and
# compared in the clock after, so that the choice by slot and the
# comparison are not one path.
#
# The constant words of the IPv4 header, 0x4500, 0x4000 and 0x4011, and
# the 28 of its total length come to 0xc52d; the UDP length is summed
# twice, in the pseudo header and in the header, with the protocol's 17:
# 2 L + 33. Neither sum carries for a payload that is sent.

from migen import Case, If, Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import packet, stream
from migen.genlib.fsm import FSM, NextState, NextValue

from bitqan.common.frame_gate import FrameGate
from bitqan.common.payload_queue import ones_add
from bitqan.net.frame import (NET_CHECKSUM_BITS, NET_CSUM_UDP, NET_ETHERTYPE_IPV4, NET_IP_BITS,
                              NET_IPV4_IHL_MIN, NET_IPV4_VERSION, NET_IPV4_VERSION_IHL,
                              NET_LENGTH_BITS, NET_MAC_BITS, NET_PORT_BITS,
                              NET_PROTOCOL_UDP, NET_SDR_IP, NET_SLOT_BITS,
                              NET_UDP_FRAME_HEADERS_SIZE, frame, slot_entry)
from bitqan.slots.headers import (SLOT_IP_FLAGS, SLOT_IP_TTL, SLOT_UDP_HEADER_SIZE,
                                  SLOT_UDP_HEADERS_SIZE, slot_header)
from bitqan.slots.layouts import (SLOT_TX_BYTES, SLOT_TX_DROPPED, SLOT_TX_FRAMES, event_index,
                                  slot_tx, slots_collected, slots_event, slots_event_sum,
                                  slots_framed, slots_headed, slots_values_tx)
from bitqan.slots.roles import SLOT_SENDERS

# The fields of a payload's words that pass the stage `words`.
WRAP_WORD_FIELDS = {"valid", "ready", "last", "data", "be"}

# The two adders' constant terms (the file's comment): the IPv4 header's
# constant words and the 28 of its total length; twice the UDP header's
# length and the protocol.
WRAP_HEADER_CONSTANT = ((NET_IPV4_VERSION_IHL << 8) + SLOT_IP_FLAGS +
                        ((SLOT_IP_TTL << 8) | NET_PROTOCOL_UDP) + SLOT_UDP_HEADERS_SIZE)
WRAP_UDP_CONSTANT = 2 * SLOT_UDP_HEADER_SIZE + NET_PROTOCOL_UDP

# A checksum of all ones, which UDP sends in place of 0 ("no checksum").
WRAP_ONES = 0xffff

# The maker's clocks behind `Take`: five more, then the gate opens.
WRAP_STEPS = 5


def halves(value):
    """A 32-bit value's upper and lower 16 bits."""
    return value[NET_CHECKSUM_BITS:], value[:NET_CHECKSUM_BITS]


class Wrap(LiteXModule):
    """Users' payloads out as frames, to the wire or to Linux.

    Streams:
      tx      dict of sending slot to its sink, slot_tx, whole and without
              a gap; only the slot holds a word.
      wire    source, net.frame, whole: slots_tx; every fact 0. Registered.
      linux   source, net.frame, whole: linux_local; `length` the frame's
              bytes, `csum` 3. Registered.
      event   source, slots_event: the bank's input `tx`, a payload's one
              outcome (tx_frames or tx_dropped). Registers.
      bytes   source, slots_event_sum: the input `tx_bytes`, a sent
              payload's length. Registers.
    Records:
      values_tx  in, slots_values_tx, from SlotRegisters.
    The frame's registers are `regs`.
    Registers: none. Clock domain: sys.
    """

    def __init__(self):
        """Builds the Wrap."""
        self.tx = {n: stream.Endpoint(slot_tx) for n in SLOT_SENDERS}
        self.wire = stream.Endpoint(frame)
        self.linux = stream.Endpoint(frame)
        self.event = stream.Endpoint(slots_event)
        self.bytes = stream.Endpoint(slots_event_sum)
        self.values_tx = Record(slots_values_tx)

        # 1, 2: the round robin over whole payloads, in the order of the
        # slots, and `collect`, which registers every user's `ready`.
        self.collect = stream.Buffer(slots_collected, pipe_valid=True, pipe_ready=True)
        self.arbiter = packet.Arbiter([self.tx[n] for n in SLOT_SENDERS], self.collect.sink)
        self.comb += Case(self.arbiter.grant, {
            k: self.collect.sink.slot.eq(n) for k, n in enumerate(SLOT_SENDERS)})

        # 3, 4: the frame's registers, and the gate that holds a payload
        # until the maker has filled them; the maker follows, as it watches
        # the Packetizer.
        self.regs = regs = self._registers()
        self.hold = stream.Gate(slots_collected)
        self.comb += self.collect.source.connect(self.hold.sink)

        # 5: the gate by the maker's verdict.
        self.admit = FrameGate(slots_collected)
        self.comb += [
            self.hold.source.connect(self.admit.sink),
            self.admit.allow.eq(regs["ok"]),
        ]

        # 6: the payload's words through a full stage, then the headers,
        # their fields from the frame's registers.
        self.words = stream.Buffer(slots_framed, pipe_valid=True, pipe_ready=True)
        self.packetizer = packet.Packetizer(slots_headed, slots_framed, slot_header)
        self.comb += [
            self.admit.source.connect(self.words.sink, keep=WRAP_WORD_FIELDS),
            self.words.source.connect(self.packetizer.sink, keep=WRAP_WORD_FIELDS),
            self._header(self.packetizer.sink, regs),
        ]
        self._maker(regs)

        # 7, 8: the way, read with the frame's first word, and a stage each.
        self.out_wire = stream.Buffer(frame, pipe_valid=True, pipe_ready=True)
        self.out_linux = stream.Buffer(frame, pipe_valid=True, pipe_ready=True)
        self.way = packet.Dispatcher(self.packetizer.source,
                                     [self.out_wire.sink, self.out_linux.sink])
        self.comb += [
            self.way.sel.eq(regs["local"]),
            self.out_linux.sink.length.eq(regs["frame_length"]),
            self.out_linux.sink.csum.eq(NET_CSUM_UDP),
            self.out_wire.source.connect(self.wire),
            self.out_linux.source.connect(self.linux),
        ]

        # The events.
        self._events(regs)

    def _registers(self):
        """The frame's registers, written by the maker and read by
        everything behind it until the frame has left. Returns them as a
        dict."""
        def reg(bits, reset_less=True):
            """A register of the frame."""
            return Signal(bits, reset_less=reset_less)

        return dict(
            slot=reg(NET_SLOT_BITS), length=reg(NET_LENGTH_BITS), ok=reg(1, False),
            set=reg(1), max_payload=reg(NET_LENGTH_BITS),
            local=reg(1, False), dst_mac=reg(NET_MAC_BITS), src_mac=reg(NET_MAC_BITS),
            src_ip=reg(NET_IP_BITS), dst_ip=reg(NET_IP_BITS), src_port=reg(NET_PORT_BITS),
            dst_port=reg(NET_PORT_BITS), total_length=reg(NET_LENGTH_BITS),
            udp_length=reg(NET_LENGTH_BITS), frame_length=reg(NET_LENGTH_BITS),
            ip_checksum=reg(NET_CHECKSUM_BITS), udp_checksum=reg(NET_CHECKSUM_BITS),
            x=reg(NET_CHECKSUM_BITS), y=reg(NET_CHECKSUM_BITS), t4=reg(NET_CHECKSUM_BITS),
            t5=reg(NET_CHECKSUM_BITS))

    def _take(self, regs):
        """The statements of `Take`: the slot's values chosen by the
        payload's slot, in this one clock (REG-001), into the frame's
        registers, with the lengths and the two terms; `ok` follows in the
        clock after, from `set` and `max_payload` taken here."""
        source = self.collect.source
        length = source.length
        shared = self.values_tx
        per_slot = {}
        for n in SLOT_SENDERS:
            v = slot_entry(shared, n)
            per_slot[n] = [
                NextValue(regs["local"], v.local),
                NextValue(regs["set"], v.set),
                NextValue(regs["max_payload"], v.max_payload),
                NextValue(regs["dst_mac"], Mux(v.local, shared.mac, v.remote_mac)),
                NextValue(regs["src_mac"], Mux(v.local, shared.local_mac, shared.mac)),
                NextValue(regs["src_ip"], Mux(v.local, NET_SDR_IP, shared.ip)),
                NextValue(regs["dst_ip"], v.remote_ip),
                NextValue(regs["src_port"], v.port),
                NextValue(regs["dst_port"], v.remote_port),
            ]
        return [
            Case(source.slot, per_slot),
            NextValue(regs["slot"], source.slot),
            NextValue(regs["length"], length),
            NextValue(regs["total_length"], length + SLOT_UDP_HEADERS_SIZE),
            NextValue(regs["udp_length"], length + SLOT_UDP_HEADER_SIZE),
            NextValue(regs["frame_length"], length + NET_UDP_FRAME_HEADERS_SIZE),
            NextValue(regs["t4"], 2 * length + WRAP_UDP_CONSTANT),
            NextValue(regs["t5"], length + WRAP_HEADER_CONSTANT),
        ]

    def _maker(self, regs):
        """The header maker: Rest, Making (six clocks, `Take` first), Open,
        Tail. It holds the payload's first word at `collect` until both
        checksums are in registers."""
        step = Signal(max=WRAP_STEPS + 1)

        # The two adders' terms in each clock of Making, and their sums, chosen
        # by the step's two lower bits alone, four ways in one level
        # (ARCH-062): the last step, 4, whose lower bits are 0's, takes no sum.
        x_in, y_in = Signal(NET_CHECKSUM_BITS), Signal(NET_CHECKSUM_BITS)
        x_add, y_add = Signal(NET_CHECKSUM_BITS), Signal(NET_CHECKSUM_BITS)
        x_term, y_term = Signal(NET_CHECKSUM_BITS), Signal(NET_CHECKSUM_BITS)
        x_sum, y_sum = Signal(NET_CHECKSUM_BITS), Signal(NET_CHECKSUM_BITS)
        self.comb += [x_sum.eq(ones_add(x_in, x_term)), y_sum.eq(ones_add(y_in, y_term))]
        src_hi, src_lo = halves(regs["src_ip"])
        dst_hi, dst_lo = halves(regs["dst_ip"])
        self.comb += Case(step[:2], {
            0: [x_in.eq(src_hi), x_term.eq(src_lo), y_in.eq(regs["src_port"]),
                y_term.eq(regs["dst_port"])],
            1: [x_in.eq(regs["x"]), x_term.eq(dst_hi), y_in.eq(regs["y"]),
                y_term.eq(regs["t4"])],
            2: [x_in.eq(regs["x"]), x_term.eq(dst_lo), y_in.eq(regs["y"]),
                y_term.eq(self.collect.source.sum)],
            3: [x_in.eq(regs["x"]), x_term.eq(regs["t5"]), y_in.eq(regs["x"]),
                y_term.eq(regs["y"])],
        })
        self.comb += [x_add.eq(x_sum), y_add.eq(y_sum)]

        # The states. `hold_last`: the payload's last word leaves `hold`.
        # Its `ready` is read through `admit`'s decision as `ok`, which that
        # decision equals for the whole payload: `ok` is set in Making's first
        # clock, before `hold` opens, and kept until the next Take. So the
        # state reads no path from `admit`'s register (ARCH-062).
        word = self.collect.source
        hold_last = Signal()
        self.comb += hold_last.eq(word.valid & word.last & self.hold.enable &
                                  (~regs["ok"] | self.words.sink.ready))
        udp = ~regs["y"]

        # `opened`: `hold` lets the payload through, a register of its own and
        # not the state's decoding. `left`: the frame's last word left the
        # Packetizer in the clock before, the register of the event `bytes`
        # (_events()); `ended`: it left while `hold` was open. So the state's
        # next value reads no path through `hold`, `admit`, `words` and the
        # Packetizer (ARCH-062).
        opened = Signal()
        ended = Signal()
        left = self.bytes.valid
        self.comb += self.hold.enable.eq(opened)

        # `Take`, in Rest, or in Tail in the clock after the frame's last
        # word left, as Rest would have taken it then: so `left`'s clock
        # costs the next payload none.
        take = If(self.collect.source.valid,
            *self._take(regs),
            NextValue(step, 0),
            NextValue(ended, 0),
            NextState("MAKING"),
        )
        self.fsm = fsm = FSM(reset_state="REST")
        fsm.act("REST", take)
        fsm.act("MAKING",
            NextValue(step, step + 1),
            Case(step, {
                # Clocks 2 to 4: x and y; in clock 2 also `ok`.
                0: [NextValue(regs["x"], x_add), NextValue(regs["y"], y_add),
                    NextValue(regs["ok"], regs["set"] & (regs["length"] <= regs["max_payload"]))],
                1: [NextValue(regs["x"], x_add), NextValue(regs["y"], y_add)],
                2: [NextValue(regs["x"], x_add), NextValue(regs["y"], y_add)],
                # Clock 5: x and y, y taking x.
                3: [NextValue(regs["x"], x_add), NextValue(regs["y"], y_add)],
                # Clock 6: both checksums, UDP's all ones for 0.
                4: [NextValue(regs["ip_checksum"], ~regs["x"]),
                    NextValue(regs["udp_checksum"], Mux(udp == 0, WRAP_ONES, udp)),
                    NextValue(opened, 1),
                    NextState("OPEN")],
            }),
        )
        fsm.act("OPEN",
            If(left, NextValue(ended, 1)),
            If(hold_last,
                NextValue(opened, 0),
                If(~regs["ok"],
                    NextState("REST"),
                ).Else(
                    NextState("TAIL"),
                ),
            ),
        )
        fsm.act("TAIL",
            If(left | ended,
                NextState("REST"),
                take,
            ),
        )

    def _header(self, sink, regs):
        """The Packetizer's header fields: the frame's registers and the
        constant fields."""
        return [
            sink.eth_target_mac.eq(regs["dst_mac"]),
            sink.eth_sender_mac.eq(regs["src_mac"]),
            sink.eth_ethernet_type.eq(NET_ETHERTYPE_IPV4),
            sink.ip_version.eq(NET_IPV4_VERSION),
            sink.ip_ihl.eq(NET_IPV4_IHL_MIN),
            sink.ip_total_length.eq(regs["total_length"]),
            sink.ip_flags_offset.eq(SLOT_IP_FLAGS),
            sink.ip_ttl.eq(SLOT_IP_TTL),
            sink.ip_protocol.eq(NET_PROTOCOL_UDP),
            sink.ip_checksum.eq(regs["ip_checksum"]),
            sink.ip_sender_ip.eq(regs["src_ip"]),
            sink.ip_target_ip.eq(regs["dst_ip"]),
            sink.udp_src_port.eq(regs["src_port"]),
            sink.udp_dst_port.eq(regs["dst_port"]),
            sink.udp_length.eq(regs["udp_length"]),
            sink.udp_checksum.eq(regs["udp_checksum"]),
        ]

    def _events(self, regs):
        """A refused payload's event at its last word; a sent frame's two at
        its last word; all from the frame's registers."""
        source = self.packetizer.source
        sent = source.valid & source.ready & source.last
        self.sync += [
            self.event.valid.eq(self.admit.dropped | sent),
            self.event.index.eq(Mux(sent, event_index(regs["slot"], SLOT_TX_FRAMES),
                                    event_index(regs["slot"], SLOT_TX_DROPPED))),
            self.bytes.valid.eq(sent),
            self.bytes.index.eq(event_index(regs["slot"], SLOT_TX_BYTES)),
            self.bytes.amount.eq(regs["length"]),
        ]
        self.comb += self.event.amount.eq(1)
