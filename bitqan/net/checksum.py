#
# checksum.py: Checksum, the one checksum unit of the network path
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
# The shared path's checksum unit: it sums a frame's IPv4 header, and its TCP
# or UDP packet with the pseudo header, as the frame's words pass it, and says
# what it found four clocks after the frame's last word (ARCH-014). It is the
# one place a frame is summed: the receive classifier takes `csum`, the
# transmit classifier the seven checksum results.
#
# Four steps, each ending in registers; a word is watched in clock c:
#   mark   c      each lane's byte sorted into the header's sum, the
#                 packet's or neither, and the word's two pairs added for
#                 each sum; the frame's facts taken from their words
#   add    c + 1  each pair added to its running sum; with the last word
#                 the totals, the packet's with the pseudo header
#   fold   c + 2  each total folded to 16 bits, its carries added back in
#   judge  c + 3  the sums compared with 0xffff and complemented: the
#                 results, and `done`
# The frame's facts travel with its end through three ranks of registers,
# so a next frame that follows at once changes nothing judge reads.
#
# Both sums are one's-complement sums of 16-bit numbers in network order:
# the byte at an even place of the frame is the high one, a byte the frame
# does not have counts as 0. The packet's sum ends with the IP packet, at
# byte 14 + T - 1: padding is not summed (REQ-NET-007).

from migen import Cat, If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.payload_queue import fold
from bitqan.net import frame as net
from bitqan.net import layouts as shared
from bitqan.net.frame import byte_is, byte_of, byte_there, ethertype_is

# A sum of 16 bits that is right: all ones.
NET_CHECKSUM_ONES = 2**net.NET_CHECKSUM_BITS - 1

# The widths of the running sums: a pair of two 16-bit numbers; the
# header's total over at most 30 numbers; the packet's over at most 32 768
# numbers and the pseudo header's.
NET_CHECKSUM_PAIR_BITS = net.NET_CHECKSUM_BITS + 1
NET_CHECKSUM_HEADER_BITS = 21
NET_CHECKSUM_PACKET_BITS = 31

# `left`, the IP packet's bytes still to come: T less the bytes of the IP
# packet before word 5, which are 6 (bytes 14 to 19).
NET_CHECKSUM_LEFT_BITS = net.NET_LENGTH_BITS + 1
NET_CHECKSUM_FIRST_LEFT_WORD = 5
NET_CHECKSUM_BEFORE_LEFT = (NET_CHECKSUM_FIRST_LEFT_WORD * net.NET_WORD_SIZE -
                            net.NET_IPV4_PLACE)

# The words of the header's facts: the EtherType and byte 14, the total
# length, the flags and the protocol, the header's checksum field.
NET_CHECKSUM_TYPE_WORD = net.NET_ETHERTYPE_PLACE // net.NET_WORD_SIZE
NET_CHECKSUM_TOTAL_WORD = net.NET_IPV4_TOTAL_PLACE // net.NET_WORD_SIZE
NET_CHECKSUM_PROTOCOL_WORD = net.NET_IPV4_PROTOCOL_PLACE // net.NET_WORD_SIZE
NET_CHECKSUM_FIELD_WORD = net.NET_IPV4_CHECKSUM_PLACE // net.NET_WORD_SIZE

# The pseudo header's addresses: lanes 2 and 3 of word 6, word 7, lanes 0
# and 1 of word 8 (bytes 26 to 33).
NET_CHECKSUM_ADDRESS_FIRST = net.NET_IPV4_SOURCE_PLACE
NET_CHECKSUM_ADDRESS_END = net.NET_IPV4_DESTINATION_PLACE + net.NET_IP_BITS // 8

# The words that depend on IHL, less IHL: the header's last two bytes are
# lanes 0 and 1 of word IHL + 3; UDP's checksum field is in lanes 0 and 1
# of word IHL + 5, TCP's in lanes 2 and 3 of word IHL + 7. And the
# shortest packet that holds each field, T - H.
NET_CHECKSUM_HEADER_LAST = (net.NET_IPV4_PLACE - 1) // net.NET_WORD_SIZE
NET_CHECKSUM_UDP_WORD = (net.NET_IPV4_PLACE + net.NET_UDP_CHECKSUM_OFFSET) // net.NET_WORD_SIZE
NET_CHECKSUM_TCP_WORD = (net.NET_IPV4_PLACE + net.NET_TCP_CHECKSUM_OFFSET) // net.NET_WORD_SIZE
NET_CHECKSUM_UDP_SHORTEST = net.NET_UDP_CHECKSUM_OFFSET + 2
NET_CHECKSUM_TCP_SHORTEST = net.NET_TCP_CHECKSUM_OFFSET + 2

# A packet can be whole only in a frame whose last word is word 6 or a
# later one: the facts of word 5 are in their registers from the clock
# after it, and a frame that ends in word 5 holds no packet anyway.
NET_CHECKSUM_WHOLE_FROM = NET_CHECKSUM_PROTOCOL_WORD + 1


class Checksum(LiteXModule):
    """Sums a frame's IPv4 header and its TCP or UDP packet as it passes.

    Streams:  `watch`, of `shared.watch`: the frame's words, each a register's
              output; never waits (`ready` is the constant 1).
    Signals:  out, all registers:
              `done`          high for one clock, the fourth after the
                              frame's last word: the first in which the
                              results below are the frame's;
              `csum`          the check, as `net.frame`'s `csum`;
              `fill_header`   IPv4 with TCP or UDP, the header whole, its
                              checksum field blank;
              `header_value`  the checksum that belongs into that field;
              `fill_packet`   TCP or UDP, not a fragment, whole, its
                              checksum field blank;
              `packet_word`   the word that holds that field;
              `packet_high`   0: lanes 0 and 1 (UDP); 1: lanes 2 and 3;
              `packet_value`  the checksum that belongs into that field,
                              0xffff for a UDP sum of 0.
              The results hold from `done` until the next frame's.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the unit; it has no parameter."""
        self.watch = stream.Endpoint(shared.watch)
        self.done = Signal()

        # RST-001: the results are datapath registers, read only with
        # `done`; `done` is control and has its reset.
        self.csum = Signal(net.NET_CSUM_BITS, reset_less=True)
        self.fill_header = Signal(reset_less=True)
        self.header_value = Signal(net.NET_CHECKSUM_BITS, reset_less=True)
        self.fill_packet = Signal(reset_less=True)
        self.packet_word = Signal(shared.NET_INDEX_BITS, reset_less=True)
        self.packet_high = Signal(reset_less=True)
        self.packet_value = Signal(net.NET_CHECKSUM_BITS, reset_less=True)

        # A watching module never holds the frame.
        self.comb += self.watch.ready.eq(1)

        facts = self._facts()
        ends = self._mark(facts)
        self._add(facts, ends)
        self._fold(ends)
        self._judge(ends)

    def _facts(self):
        """The frame's facts, each taken from its word into a register: the
        mark step reads them for the words behind. Returns them as a dict
        of signals, with `header_last`, the word of the header's last two
        bytes, `field_word`, the word of the transport's checksum, and
        `reach`, a bit a lane: `left` is more than the lane's number, a
        register beside `left`, so that the mark step compares nothing of
        `left` (ARCH-062); and `past_last` and `at_last`, the word watched
        behind the header's last or at it, registers made with the word
        before, from words 4 on, so that the mark step compares no index
        with `header_last` (ARCH-062)."""
        watch = self.watch
        index = watch.index
        f = {name: Signal(width, reset_less=True, name=name) for name, width in (
            ("ipv4", 1), ("header_last", shared.NET_INDEX_BITS), ("left", NET_CHECKSUM_LEFT_BITS),
            ("fragment", 1), ("tcp", 1), ("udp", 1), ("pseudo", NET_CHECKSUM_LEFT_BITS),
            ("long_enough", 1), ("field_word", shared.NET_INDEX_BITS), ("header_blank", 1),
            ("packet_blank", 1), ("reach", net.NET_WORD_SIZE), ("header_before", shared.NET_INDEX_BITS),
            ("past_last", 1), ("at_last", 1))}

        # Word 3: IPv4 by its EtherType, version and IHL; the header's last
        # word, IHL + 3. Word 0 says no IPv4 until then.
        version_ihl = byte_of(watch.data, net.NET_IPV4_PLACE)
        ihl = version_ihl[:4]
        is_ipv4 = (ethertype_is(watch, net.NET_ETHERTYPE_IPV4) &
                   byte_there(watch, net.NET_IPV4_PLACE) &
                   (version_ihl[4:] == net.NET_IPV4_VERSION) & (ihl >= net.NET_IPV4_IHL_MIN))

        # Word 4: the IP packet's bytes still to come from word 5's first
        # byte on, T - 6, not below 0; four less with each later word.
        total = Cat(byte_of(watch.data, net.NET_IPV4_TOTAL_PLACE + 1),
                    byte_of(watch.data, net.NET_IPV4_TOTAL_PLACE))
        left = f["left"]

        # Word 5: a fragment, the protocol, the pseudo header's protocol
        # plus T - H, whether T - H holds the checksum field, and the
        # field's word. T is `left` + 6, H is 4 x IHL.
        flags = byte_of(watch.data, net.NET_IPV4_FLAGS_PLACE)
        offset = byte_of(watch.data, net.NET_IPV4_FLAGS_PLACE + 1)
        protocol = byte_of(watch.data, net.NET_IPV4_PROTOCOL_PLACE)
        tcp_now = byte_is(watch, net.NET_IPV4_PROTOCOL_PLACE, net.NET_PROTOCOL_TCP)
        header_size = f["header_last"] - NET_CHECKSUM_HEADER_LAST
        ip_length = left + NET_CHECKSUM_BEFORE_LEFT
        shortest = Mux(tcp_now, NET_CHECKSUM_TCP_SHORTEST, NET_CHECKSUM_UDP_SHORTEST)
        field_word = Mux(tcp_now, NET_CHECKSUM_TCP_WORD, NET_CHECKSUM_UDP_WORD)

        # The checksum field of the transport, in the word that holds it.
        self.field_blank = Signal()
        self.comb += self.field_blank.eq(Mux(f["tcp"],
            byte_is(watch, 2, 0) & byte_is(watch, 3, 0),
            byte_is(watch, 0, 0) & byte_is(watch, 1, 0)))

        self.sync += If(watch.valid,
            If(index == 0, f["ipv4"].eq(0)),
            If(index == NET_CHECKSUM_TYPE_WORD,
                f["ipv4"].eq(is_ipv4),
                f["header_last"].eq(ihl + NET_CHECKSUM_HEADER_LAST),
                f["header_before"].eq(ihl + NET_CHECKSUM_HEADER_LAST - 1),
                f["past_last"].eq(ihl + NET_CHECKSUM_HEADER_LAST < NET_CHECKSUM_TYPE_WORD + 1),
                f["at_last"].eq(ihl + NET_CHECKSUM_HEADER_LAST == NET_CHECKSUM_TYPE_WORD + 1),
            ).Elif(index > NET_CHECKSUM_TYPE_WORD,
                f["past_last"].eq(f["past_last"] | f["at_last"]),
                f["at_last"].eq(index == f["header_before"]),
            ),
            If(index == NET_CHECKSUM_TOTAL_WORD,
                left.eq(Mux(total >= NET_CHECKSUM_BEFORE_LEFT, total - NET_CHECKSUM_BEFORE_LEFT,
                            0)),
                f["reach"].eq(Cat(*[total > NET_CHECKSUM_BEFORE_LEFT + lane
                                    for lane in range(net.NET_WORD_SIZE)])),
            ).Elif(index > NET_CHECKSUM_TOTAL_WORD,
                left.eq(Mux(left >= net.NET_WORD_SIZE, left - net.NET_WORD_SIZE, 0)),
                f["reach"].eq(Cat(*[left > net.NET_WORD_SIZE + lane
                                    for lane in range(net.NET_WORD_SIZE)])),
            ),
            If(index == NET_CHECKSUM_PROTOCOL_WORD,
                f["fragment"].eq(byte_there(watch, net.NET_IPV4_FLAGS_PLACE + 1) &
                                 (((flags & net.NET_IPV4_FRAGMENT_HIGH) != 0) | (offset != 0))),
                f["tcp"].eq(tcp_now),
                f["udp"].eq(byte_is(watch, net.NET_IPV4_PROTOCOL_PLACE, net.NET_PROTOCOL_UDP)),
                f["pseudo"].eq(protocol + ip_length - net.NET_WORD_SIZE * header_size),
                f["long_enough"].eq(ip_length >= net.NET_WORD_SIZE * header_size + shortest),
                f["field_word"].eq(header_size + field_word),
            ),
            If(index == NET_CHECKSUM_FIELD_WORD,
                f["header_blank"].eq(byte_is(watch, net.NET_IPV4_CHECKSUM_PLACE, 0) &
                                     byte_is(watch, net.NET_IPV4_CHECKSUM_PLACE + 1, 0)),
            ),
            If((index > NET_CHECKSUM_FIELD_WORD) & (index == f["field_word"]),
                f["packet_blank"].eq(self.field_blank),
            ),
        )
        return f

    def _mark(self, f):
        """The mark step, in the clock a word is watched: each lane's byte
        into the header's pair, the packet's or neither, and the frame's
        end into the first rank. Returns the three ranks of the end, each
        a dict of signals."""
        watch = self.watch
        index = watch.index
        lanes = range(net.NET_WORD_SIZE)

        # A byte the frame does not have counts as 0.
        byte = [Mux(byte_there(watch, lane), byte_of(watch.data, lane), 0) for lane in lanes]

        # The header: lanes 2 and 3 of word 3, words 4 to IHL + 2, lanes 0
        # and 1 of word IHL + 3. The header's last word is only known from
        # word 4 on.
        behind_type = index > NET_CHECKSUM_TYPE_WORD
        in_header = [(index == NET_CHECKSUM_TYPE_WORD) & (lane >= 2) |
                     behind_type & ~f["past_last"] & ~f["at_last"] |
                     behind_type & f["at_last"] & (lane < 2) for lane in lanes]

        # The packet: the addresses of the pseudo header (bytes 26 to 33),
        # and the IP packet from lanes 2 and 3 of word IHL + 3 on, while
        # `left` is more than the lane's number.
        word_first = NET_CHECKSUM_ADDRESS_FIRST // net.NET_WORD_SIZE
        word_end = NET_CHECKSUM_ADDRESS_END // net.NET_WORD_SIZE
        in_address = [(index == word_first) & (lane >= NET_CHECKSUM_ADDRESS_FIRST % net.NET_WORD_SIZE) |
                      (index > word_first) & (index < word_end) |
                      (index == word_end) & (lane < NET_CHECKSUM_ADDRESS_END % net.NET_WORD_SIZE)
                      for lane in lanes]
        in_packet = [in_address[lane] |
                     behind_type & f["reach"][lane] &
                     (f["past_last"] | f["at_last"] & (lane >= 2))
                     for lane in lanes]

        # Each sum's pair: lanes 0 and 1 as one number, lanes 2 and 3 as the
        # other, the lower lane the high byte. The marked bytes go into
        # registers, and their two numbers are added behind them, in the add
        # step's clock, so that the marks and the addition are not one path
        # (ARCH-062).
        def kept(marks):
            """The word's marked bytes, a byte that is not marked 0."""
            return Cat(*[Mux(marks[lane], byte[lane], 0) for lane in lanes])

        header_bytes = Signal(net.NET_DATA_BITS, reset_less=True)
        packet_bytes = Signal(net.NET_DATA_BITS, reset_less=True)
        self.marked = Signal()
        self.coming_first = Signal()
        self.comb += self.coming_first.eq(watch.valid & (index == 0))
        self.sync += [
            self.marked.eq(watch.valid),
            If(watch.valid,
                header_bytes.eq(kept(in_header)),
                packet_bytes.eq(kept(in_packet)),
            ),
        ]

        def pair(marked):
            """The two numbers of a word's marked bytes, added."""
            return Cat(marked[8:16], marked[0:8]) + Cat(marked[24:32], marked[16:24])

        self.header_pair = Signal(NET_CHECKSUM_PAIR_BITS)
        self.packet_pair = Signal(NET_CHECKSUM_PAIR_BITS)
        self.comb += [self.header_pair.eq(pair(header_bytes)),
                      self.packet_pair.eq(pair(packet_bytes))]

        # The end's first rank, with the last word: the kind (IPv4, not a
        # fragment, the packet whole and long enough), the header to fill,
        # the packet's field blank, its word and lanes. Whole: the last
        # word's bytes reach the packet's end; the header's last byte is
        # lane 1 of word IHL + 3.
        ranks = [self._rank() for _ in range(3)]
        count = stream.byte_count(watch.be)
        whole = (index >= NET_CHECKSUM_WHOLE_FROM) & (f["left"] <= count)
        header_whole = behind_type & (f["past_last"] | f["at_last"] & watch.be[1])
        kind = f["ipv4"] & ~f["fragment"] & whole & f["long_enough"]
        on_field = (index > NET_CHECKSUM_FIELD_WORD) & (index == f["field_word"])
        first = ranks[0]
        self.sync += [
            first["end"].eq(watch.valid & watch.last),
            If(watch.valid & watch.last,
                first["tcp"].eq(kind & f["tcp"]),
                first["udp"].eq(kind & f["udp"]),
                first["header_fill"].eq(f["ipv4"] & (f["tcp"] | f["udp"]) & header_whole &
                                        f["header_blank"]),
                first["packet_blank"].eq(Mux(on_field, self.field_blank, f["packet_blank"])),
                first["packet_word"].eq(f["field_word"]),
                first["packet_high"].eq(f["tcp"]),
            ),
        ]

        # The end's two further ranks, loaded in c + 1 and c + 2.
        for before, after in zip(ranks, ranks[1:]):
            self.sync += [
                after["end"].eq(before["end"]),
                If(before["end"], *[after[name].eq(before[name])
                                    for name in before if name != "end"]),
            ]
        return ranks

    def _rank(self):
        """One rank of the end: the end bit (reset 0) and the frame's facts
        (no reset). Returns it as a dict of signals."""
        rank = {name: Signal(width, reset_less=True) for name, width in (
            ("tcp", 1), ("udp", 1), ("header_fill", 1), ("packet_blank", 1),
            ("packet_word", shared.NET_INDEX_BITS), ("packet_high", 1))}
        rank["end"] = Signal()
        return rank

    def _add(self, f, ends):
        """The add step, in c + 1: each pair onto its running sum, which a
        frame's first pair starts anew; with the last pair the totals, the
        packet's with the pseudo header as a third number."""
        # A running sum is the sum of the frame's marked words before the
        # one marked now, 0 for a frame's first. It is taken that way into
        # the register as the word arrives, a clock before it is marked:
        # a frame's first word (`coming_first`) starts it at 0, after the word
        # marked in that clock, the last of the frame before, has had its
        # total. So the additions read no choice in front of them (ARCH-062).
        header_before = Signal(NET_CHECKSUM_HEADER_BITS, reset_less=True)
        packet_before = Signal(NET_CHECKSUM_PACKET_BITS, reset_less=True)
        self.header_total = Signal(NET_CHECKSUM_HEADER_BITS, reset_less=True)
        self.packet_total = Signal(NET_CHECKSUM_PACKET_BITS, reset_less=True)
        for before, pair in ((header_before, self.header_pair),
                             (packet_before, self.packet_pair)):
            self.sync += If(self.coming_first,
                before.eq(0),
            ).Elif(self.marked,
                before.eq(before + pair),
            )
        self.sync += If(self.marked & ends[0]["end"],
            self.header_total.eq(header_before + self.header_pair),
            self.packet_total.eq(packet_before + self.packet_pair + f["pseudo"]),
        )

    def _fold(self, ends):
        """The fold step, in c + 2: each total to 16 bits."""
        self.header_sum = Signal(net.NET_CHECKSUM_BITS, reset_less=True)
        self.packet_sum = Signal(net.NET_CHECKSUM_BITS, reset_less=True)
        self.sync += If(ends[1]["end"],
            self.header_sum.eq(fold(self.header_total)),
            self.packet_sum.eq(fold(self.packet_total)),
        )

    def _judge(self, ends):
        """The judge step, in c + 3: the eight results from the sums and
        the end's last rank, and `done`."""
        end = ends[2]
        header_right = self.header_sum == NET_CHECKSUM_ONES
        packet_right = self.packet_sum == NET_CHECKSUM_ONES
        complement = Signal(net.NET_CHECKSUM_BITS)
        self.comb += complement.eq(~self.packet_sum)

        # csum: UDP right, TCP right, UDP without a checksum, or nothing.
        csum = Mux(end["udp"] & header_right & end["packet_blank"], net.NET_CSUM_UDP_BLANK,
               Mux(end["udp"] & header_right & packet_right, net.NET_CSUM_UDP,
               Mux(end["tcp"] & header_right & packet_right, net.NET_CSUM_TCP,
                   net.NET_CSUM_NONE)))

        # The values to fill: complements; UDP sends a sum of 0 as 0xffff
        # (REQ-NET-007).
        self.sync += [
            self.done.eq(end["end"]),
            If(end["end"],
                self.csum.eq(csum),
                self.fill_header.eq(end["header_fill"]),
                self.header_value.eq(~self.header_sum),
                self.fill_packet.eq((end["tcp"] | end["udp"]) & end["packet_blank"]),
                self.packet_word.eq(end["packet_word"]),
                self.packet_high.eq(end["packet_high"]),
                self.packet_value.eq(Mux(end["udp"] & (complement == 0), NET_CHECKSUM_ONES,
                                         complement)),
            ),
        ]
