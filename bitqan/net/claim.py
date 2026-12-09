#
# claim.py: Claim, whether a frame is a slot's, and which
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
# The shared path's claim: it watches a frame and says whether it is a UDP
# packet for one of the slots, and for which (REQ-NET-001, -007; on Linux's
# transmit side REQ-NET-005): the MAC and the IPv4 address it is for, IPv4
# without options, no fragment, UDP, a slot's port, and its 42 bytes of headers
# whole. The lowest slot whose port matches wins; a port of 0 matches nothing.
#
# Clock by clock: words 0, 1, 3, 5, 7 and 8 each load a flag of their
# own with their check, word 0 also clears `claimed`; word 9 registers a
# bit per slot whose port matched, while every flag holds (`ok`); word
# 10 gives the answer with bytes 40 and 41 there. Whether a claimed
# frame comes from the slot's remote, and whether it is sound, is the
# slots' to say.

from functools import reduce
from operator import and_

from migen import Cat, If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net import frame as net
from bitqan.net import layouts as shared
from bitqan.net.frame import address_byte, byte_is, byte_of, byte_there, ethertype_bytes

# The bytes of the destination's address that a claimed frame must have.
NET_CLAIM_IP_SIZE = net.NET_IP_BITS // 8

# The words of the checks: the destination's MAC (0, 1), the EtherType
# and the header's first byte (3), the flags and the protocol (5), the
# destination's address (7, 8), the port (9), the headers' last bytes
# (10).
NET_CLAIM_PORT_WORD = net.NET_UDP_PORT_PLACE // net.NET_WORD_SIZE
NET_CLAIM_END_PLACE = net.NET_UDP_FRAME_HEADERS_SIZE - 1
NET_CLAIM_END_WORD = NET_CLAIM_END_PLACE // net.NET_WORD_SIZE


class Claim(LiteXModule):
    """Says whether a frame is a UDP packet for one of the slots, and for
    which.

    Streams:  `watch`, of `shared.watch`: the frame's words, each a register's
              output; never waits (`ready` is the constant 1).
    Signals:  in, compared in the clock a word is watched, each a register
              of its owner (or a constant):
              `mac`, `mac_set`  the MAC address a claimed frame is for,
                                and that it is set;
              `ip`, `ip_set`    the IPv4 address it is for, and that it is
                                set;
              `ports`           per slot the UDP port it is to, a list of
                                NET_SLOT_COUNT signals of 16 bits
                                (`claims`');
              `sides`           a bit per slot: the slot claims on this
                                side.
              out, registers that hold from the clock after the frame's
              last word until the next frame's first word is watched, that
              clock included:
              `claimed`  the frame is a slot's;
              `slot`     the slot, the lowest whose port matched.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the claim; it has no parameter."""
        self.watch = stream.Endpoint(shared.watch)
        self.mac = Signal(net.NET_MAC_BITS)
        self.mac_set = Signal()
        self.ip = Signal(net.NET_IP_BITS)
        self.ip_set = Signal()
        self.ports = [Signal(net.NET_PORT_BITS) for _ in range(net.NET_SLOT_COUNT)]
        self.sides = Signal(net.NET_SLOT_COUNT)
        # RST-001: the results are datapath registers, set by every
        # frame's words before they are read.
        self.claimed = Signal(reset_less=True)
        self.slot = Signal(net.NET_SLOT_BITS, reset_less=True)
        watch = self.watch
        index = watch.index
        self.comb += watch.ready.eq(1)

        # Each word's check, by the place of its bytes: a list of
        # (bytes' places, expected values) a word.
        dst = net.NET_IPV4_DESTINATION_PLACE
        expected = [(k, address_byte(self.mac, k)) for k in range(net.NET_MAC_SIZE)]
        expected += ethertype_bytes(net.NET_ETHERTYPE_IPV4)
        expected += [(net.NET_IPV4_PLACE, net.NET_IPV4_VERSION_IHL),
                     (net.NET_IPV4_FLAGS_PLACE + 1, 0),
                     (net.NET_IPV4_PROTOCOL_PLACE, net.NET_PROTOCOL_UDP)]
        expected += [(dst + k, address_byte(self.ip, k)) for k in range(NET_CLAIM_IP_SIZE)]
        checks = {}
        for place, value in expected:
            checks.setdefault(place // net.NET_WORD_SIZE, []).append(byte_is(watch, place, value))

        # The rest of the checks: the flags' byte without the fragment's
        # bits, the two addresses set.
        flags = net.NET_IPV4_FLAGS_PLACE
        checks[flags // net.NET_WORD_SIZE].append(
            byte_there(watch, flags) &
            ((byte_of(watch.data, flags) & net.NET_IPV4_FRAGMENT_HIGH) == 0))
        checks[0].append(self.mac_set)
        checks[dst // net.NET_WORD_SIZE].append(self.ip_set)

        # Word 9: a bit per slot whose port is the frame's, the frame's not
        # 0 (REQ-NET-001), cleared while `ok` is 0.
        port_place = net.NET_UDP_PORT_PLACE
        port = Cat(byte_of(watch.data, port_place + 1), byte_of(watch.data, port_place))
        port_there = byte_there(watch, port_place) & byte_there(watch, port_place + 1)
        hits = Signal(net.NET_SLOT_COUNT, reset_less=True)
        passed = {word: Signal(reset_less=True, name=f"passed{word}") for word in checks}
        ok = reduce(and_, passed.values())
        hit_now = Cat(*[ok & port_there & (port != 0) & self.sides[s] & (port == self.ports[s])
                        for s in range(net.NET_SLOT_COUNT)])

        # Word 10: some slot hit, with the headers' last two bytes there;
        # the lowest slot of the hits.
        lowest = net.NET_SLOT_COUNT - 1
        for s in reversed(range(net.NET_SLOT_COUNT - 1)):
            lowest = Mux(hits[s], s, lowest)
        whole = (byte_there(watch, NET_CLAIM_END_PLACE - 1) &
                 byte_there(watch, NET_CLAIM_END_PLACE))

        # The steps, word by word: each check into its own flag, so that
        # no selection by the word's index stands behind the comparisons
        # (ARCH-062); RST-001: datapath registers, each loaded by its
        # word before word 9 reads them all.
        self.sync += If(watch.valid,
            If(index == 0, self.claimed.eq(0)),
            *[If(index == word, passed[word].eq(reduce(and_, terms)))
              for word, terms in sorted(checks.items())],
            If(index == NET_CLAIM_PORT_WORD, hits.eq(hit_now)),
            If(index == NET_CLAIM_END_WORD,
                self.claimed.eq((hits != 0) & whole),
                self.slot.eq(lowest),
            ),
        )
