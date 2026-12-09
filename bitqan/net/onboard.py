#
# onboard.py: RangeCheck, whether a frame names the on-board range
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
# The shared path's range check: it watches a frame and says whether it names
# the on-board range, 192.0.2.0/24 (REQ-NET-005): an IPv4 source or destination
# address, or an ARP sender's or target's protocol address, whose first three
# bytes are the range's. The IPv4 header's length is not looked at: the
# addresses do not move with it. A VLAN tag hides both kinds; neither side
# sends one.

from migen import If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net import frame as net
from bitqan.net import layouts as shared
from bitqan.net.frame import byte_is, ethertype_is

# The range's three bytes, first on the wire first.
NET_RANGE_BYTES = net.NET_ONBOARD_PREFIX.to_bytes(3, "big")

# The four addresses, each by its EtherType and its first byte's place.
NET_RANGE_ADDRESSES = (
    (net.NET_ETHERTYPE_IPV4, net.NET_IPV4_SOURCE_PLACE),
    (net.NET_ETHERTYPE_IPV4, net.NET_IPV4_DESTINATION_PLACE),
    (net.NET_ETHERTYPE_ARP, net.NET_ARP_SENDER_PLACE),
    (net.NET_ETHERTYPE_ARP, net.NET_ARP_TARGET_PLACE),
)

# The lane in which an address that spans two words begins: its first two
# bytes are lanes 2 and 3 of one word, its third lane 0 of the next.
NET_RANGE_SPLIT_LANE = 2


class RangeCheck(LiteXModule):
    """Says whether a frame names the on-board range.

    Streams:  `watch`, of `shared.watch`: the frame's words, each a register's
              output; never waits (`ready` is the constant 1).
    Signals:  out, a register:
              `named`  the frame names the range; it holds from the clock
                       after the frame's last word until the next frame's
                       first word is watched, that clock included.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the check; it has no parameter: the range is the
        constant NET_ONBOARD_PREFIX."""
        self.watch = stream.Endpoint(shared.watch)
        # RST-001: a datapath register, cleared by every frame's word 0.
        self.named = Signal(reset_less=True)
        watch = self.watch
        index = watch.index
        self.comb += watch.ready.eq(1)

        # Word 3: the frame's kind, by its EtherType. Every word: whether
        # its lanes 2 and 3 begin the range, for an address that ends in
        # the next word. RST-001: datapath registers.
        kinds = {kind: Signal(reset_less=True)
                 for kind in (net.NET_ETHERTYPE_IPV4, net.NET_ETHERTYPE_ARP)}
        type_word = net.NET_ETHERTYPE_PLACE // net.NET_WORD_SIZE
        head = Signal(reset_less=True)
        self.sync += If(watch.valid,
            head.eq(byte_is(watch, NET_RANGE_SPLIT_LANE, NET_RANGE_BYTES[0]) &
                    byte_is(watch, NET_RANGE_SPLIT_LANE + 1, NET_RANGE_BYTES[1])),
            *[If(index == type_word,
                kinds[kind].eq(ethertype_is(watch, kind)))
              for kind in kinds],
        )

        # Word 0 clears the answer; the word in which an address ends sets
        # it where the address begins with the range.
        cases = []
        for kind, place in NET_RANGE_ADDRESSES:
            end = place + len(NET_RANGE_BYTES) - 1
            if place // net.NET_WORD_SIZE == end // net.NET_WORD_SIZE:
                match = byte_is(watch, place, NET_RANGE_BYTES[0])
                match = match & byte_is(watch, place + 1, NET_RANGE_BYTES[1])
            else:
                assert place % net.NET_WORD_SIZE == NET_RANGE_SPLIT_LANE
                match = head
            match = match & byte_is(watch, end, NET_RANGE_BYTES[2]) & kinds[kind]
            cases.append(If((index == end // net.NET_WORD_SIZE) & match, self.named.eq(1)))
        self.sync += If(watch.valid,
            If(index == 0, self.named.eq(0)),
            *cases,
        )
