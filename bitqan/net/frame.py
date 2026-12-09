#
# frame.py: the layouts, records and constants of the network path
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
# What the shared path, the Ethernet port, Linux's MAC and the UDP slots
# share, declared once (IF-001, ARCH-017): plain data, and helpers that
# are expressions and build no logic: a frame's bytes, an EtherType's, an
# address's, the slots' on-board MAC. It imports none of the blocks that
# import it (ARCH-080). What the shared path alone uses is in layouts.py
# (WORK-002).
#
# A frame is its bytes from the destination address to the last payload
# byte, without preamble and check sequence, as 32-bit words: byte k is in
# word k / 4, lane k mod 4, bits 8 x lane upward; `be` has a bit per lane,
# only a frame's last word may be partly valid, from lane 0 up, and a frame
# has at least one byte. This is LiteEth's order at the MAC.
#
# A stream of `frame` is of one of three kinds:
#   arriving  the facts and `error` are valid with the last word; the
#             stream never waits, but linux_tx may;
#   whole     the facts are valid with every word, without a gap between
#             a frame's words; behind a store no frame is bad;
#   wire      as whole, without facts.
# A stream that has no use for a fact ties it to 0.
#
# A status record is a layout of levels, each a register's output, in sys
# (ARCH-030). An address or a port in a record or a register is a
# number whose most significant byte is its first byte on the wire:
# 02:25:a3:00:00:01 is 0x0225a3000001, 10.0.0.5 is 0x0a000005.

from functools import reduce
from operator import and_

from migen import Mux, bits_for, log2_int

from liteeth.common import (arp_header_fields, ethernet_type_arp, ethernet_type_ip,
                            ipv4_header_fields, ipv4_header_length, mac_header_fields,
                            mac_header_length, udp_header_fields, udp_header_length,
                            udp_protocol)
from litex.soc.interconnect.stream import EndpointDescription

# The ceilings of net_mtu, net_linux_mtu and net_sdr_mtu and the limits after
# reset: limits.py's, plain data, given on to the blocks from here.
from bitqan.net.limits import NET_LINUX_PACKET_MAX, NET_PACKET_RESET, NET_PORT_PACKET_MAX, NET_SDR_PACKET_MAX  # noqa: F401

# The longest frame in bytes on linux_tx (ARCH-013): Linux's MAC limits
# by it, the shared path sizes its transmit store by it.
LINUX_TX_FRAME_MAX = 9022

# The words of the path.
NET_DATA_BITS = 32                          # Bits of a frame's word.
NET_WORD_SIZE = NET_DATA_BITS // 8          # Bytes of a frame's word.
NET_LANE_BITS = log2_int(NET_WORD_SIZE)     # Bits of a byte's lane.
NET_ALL_LANES = 2**NET_WORD_SIZE - 1        # `be` of a full word.
NET_LENGTH_BITS = 16                        # A frame's or a packet's bytes.

# The slots: claims has as many entries, `slot` the bits for their numbers.
NET_SLOT_COUNT = 8
NET_SLOT_BITS = bits_for(NET_SLOT_COUNT - 1)

# The headers, as LiteEth's descriptions have them: Ethernet's, and
# Ethernet, IPv4 without options and UDP, which a claimed frame has whole.
NET_ETH_HEADER_SIZE = mac_header_length
NET_UDP_FRAME_HEADERS_SIZE = mac_header_length + ipv4_header_length + udp_header_length
NET_ETHERTYPE_IPV4 = ethernet_type_ip
NET_ETHERTYPE_ARP = ethernet_type_arp
NET_PROTOCOL_TCP = 6
NET_PROTOCOL_UDP = udp_protocol

# The places in a frame of the header bytes the shared path reads, from
# LiteEth's descriptions of the headers: the EtherType; IPv4's first byte
# (version and IHL), total length, flags, protocol, header checksum and
# addresses; ARP's two protocol addresses; the UDP destination port behind
# an IPv4 header without options.
NET_ETHERTYPE_PLACE = mac_header_fields["ethernet_type"].byte
NET_IPV4_PLACE = mac_header_length
NET_IPV4_TOTAL_PLACE = NET_IPV4_PLACE + ipv4_header_fields["total_length"].byte
NET_IPV4_FLAGS_PLACE = NET_IPV4_PLACE + ipv4_header_fields["flags_offset"].byte
NET_IPV4_PROTOCOL_PLACE = NET_IPV4_PLACE + ipv4_header_fields["protocol"].byte
NET_IPV4_CHECKSUM_PLACE = NET_IPV4_PLACE + ipv4_header_fields["checksum"].byte
NET_IPV4_SOURCE_PLACE = NET_IPV4_PLACE + ipv4_header_fields["sender_ip"].byte
NET_IPV4_DESTINATION_PLACE = NET_IPV4_PLACE + ipv4_header_fields["target_ip"].byte
NET_ARP_SENDER_PLACE = mac_header_length + arp_header_fields["sender_ip"].byte
NET_ARP_TARGET_PLACE = mac_header_length + arp_header_fields["target_ip"].byte
NET_UDP_PORT_PLACE = (mac_header_length + ipv4_header_length +
                      udp_header_fields["dst_port"].byte)

# IPv4's version, the IHL of a header without options, and the two bytes
# of a header that begins so; the bits of the flags' byte that mark a
# fragment (more fragments, the offset's high bits).
NET_IPV4_VERSION = 4
NET_IPV4_IHL_MIN = ipv4_header_length // NET_WORD_SIZE
NET_IPV4_VERSION_IHL = NET_IPV4_VERSION << 4 | NET_IPV4_IHL_MIN
NET_IPV4_FRAGMENT_HIGH = 0x3f

# The checksum fields' offsets in their transport's header: UDP's from
# LiteEth's description, TCP's (LiteEth has none) from RFC 9293.
NET_UDP_CHECKSUM_OFFSET = udp_header_fields["checksum"].byte
NET_TCP_CHECKSUM_OFFSET = 16

# The places of the IPv4 identification and of the TCP header behind an
# IPv4 header without options, its sequence number and its data offset
# (the flags in the byte behind), which Linux's MAC reads in a job's
# headers; TCP's offsets from RFC 9293.
NET_IPV4_IDENTIFICATION_PLACE = NET_IPV4_PLACE + ipv4_header_fields["identification"].byte
NET_TCP_PLACE = mac_header_length + ipv4_header_length
NET_TCP_SEQUENCE_PLACE = NET_TCP_PLACE + 4
NET_TCP_OFFSET_PLACE = NET_TCP_PLACE + 12


# The on-board range, 192.0.2.0/24: its three bytes, Linux's address in it
# and the slots' side's.
NET_ONBOARD_PREFIX = 0xc00002
NET_LINUX_IP = NET_ONBOARD_PREFIX << 8 | 1
NET_SDR_IP = NET_ONBOARD_PREFIX << 8 | 2

# The bits in which the slots' on-board MAC differs from Linux's: all but
# the two flag bits of the first byte.
NET_ONBOARD_MAC_FLIP = 0xfcffffffffff

# The widths of the records' addresses, ports and the station's hash.
NET_MAC_BITS = 48
NET_MAC_SIZE = NET_MAC_BITS // 8
NET_IP_BITS = 32
NET_PORT_BITS = 16
NET_HASH_BITS = 64
NET_CHECKSUM_BITS = 16                      # A checksum or a sum of 16 bits.

# `csum`, what the one check of a received frame's checksums found
# (ARCH-014): nothing verified; UDP without a checksum, the header
# right; TCP right; UDP right.
NET_CSUM_NONE = 0
NET_CSUM_UDP_BLANK = 1
NET_CSUM_TCP = 2
NET_CSUM_UDP = 3
NET_CSUM_BITS = bits_for(NET_CSUM_UDP)

# frame: every frame stream of the path. Its payload is a word and its
# marks; its facts are the frame's: its bytes, the slot it is for, what
# the checksum check found, and whether Linux asks for its blank checksums
# to be written (ARCH-014).
frame = EndpointDescription(
    payload_layout=[
        ("data", NET_DATA_BITS),
        ("be", NET_WORD_SIZE),
        ("error", 1),
    ],
    param_layout=[
        ("length", NET_LENGTH_BITS),
        ("slot", NET_SLOT_BITS),
        ("csum", NET_CSUM_BITS),
        ("fill", 1),
    ])

# station, from Linux's MAC: what Linux's driver asked to receive.
station = [
    ("mac", NET_MAC_BITS),
    ("copy_all", 1),
    ("no_broadcast", 1),
    ("multicast_hash", 1),
    ("unicast_hash", 1),
    ("hash", NET_HASH_BITS),
]

def slot_name(n):
    """Slot n's entry in a record with an entry per slot (claims; the
    slots' values_rx and values_tx): the one place that names them."""
    return f"slot_{n}"


def slot_entry(record, n):
    """Slot n's entry of a record whose layout names its entries by
    slot_name()."""
    return getattr(record, slot_name(n))


# claims, from the slots: per slot the port a frame must name to be the
# slot's (0: none), and whether it is looked for on Linux's side (1) or
# the wire's. The entries are slot_0 to slot_7.
claims = [(slot_name(n), [("port", NET_PORT_BITS), ("local", 1)])
          for n in range(NET_SLOT_COUNT)]

# identity, from the shared path to the slots: the board's address as the
# slots' frames carry it, and the largest IP packets in bytes for the
# slots' frames and for Linux's, each capped by its ceiling.
identity = [
    ("mac", NET_MAC_BITS),
    ("ip", NET_IP_BITS),
    ("sdr_packet", NET_LENGTH_BITS),
    ("linux_packet", NET_LENGTH_BITS),
]


def byte_of(data, k):
    """A frame's byte in the word that holds it.

    data: the 32-bit word (`frame`'s or `watch`'s `data`), a Migen value.
    k:    the byte's place in the frame, an int; the word is k / 4's.
    Returns the 8 bits of lane k mod 4, a slice of `data`."""
    lane = k % NET_WORD_SIZE
    return data[8 * lane:8 * (lane + 1)]


def byte_there(word, k):
    """Whether a frame's word has byte k: the byte's bit of `be`.

    word: an endpoint, or a record, with the field `be` (`frame`'s or
          `watch`'s).
    k:    the byte's place in the frame, an int; the word is k / 4's.
    Returns the bit of `be` of lane k mod 4."""
    return word.be[k % NET_WORD_SIZE]


def byte_is(word, k, value):
    """Whether a frame's word has byte k and it is `value`: a byte the
    frame does not have matches nothing.

    word:  an endpoint, or a record, with `data` and `be`.
    k:     the byte's place in the frame, an int.
    value: the byte's value, an int or a Migen value of 8 bits.
    Returns a one-bit expression."""
    return (byte_of(word.data, k) == value) & byte_there(word, k)


def ethertype_bytes(kind):
    """An EtherType's two bytes at their places in a frame, in network
    order.

    kind: the EtherType, an int (NET_ETHERTYPE_IPV4, NET_ETHERTYPE_ARP).
    Returns a list of (place, byte) pairs."""
    return list(zip((NET_ETHERTYPE_PLACE, NET_ETHERTYPE_PLACE + 1), kind.to_bytes(2, "big")))


def ethertype_is(word, kind):
    """Whether a frame's word has the EtherType `kind`, both bytes.

    word: an endpoint, or a record, with `data` and `be`, the word that
          holds the EtherType.
    kind: the EtherType, an int.
    Returns a one-bit expression."""
    return reduce(and_, [byte_is(word, place, value) for place, value in ethertype_bytes(kind)])


def address_byte(address, k):
    """Byte k of an address or a port held as a number whose most
    significant byte is its first byte on the wire, as the records and
    the registers hold them.

    address: a Migen value of whole bytes (a MAC, an IPv4 address, a
             port).
    k:       the byte's place in the address, 0 its first on the wire.
    Returns the 8-bit slice."""
    low = len(address) - 8 * (k + 1)
    return address[low:low + 8]


def onboard_mac(mac):
    """The slots' MAC on the on-board link, from Linux's.

    mac: Linux's MAC as a number of 48 bits, a Migen value.
    Returns Linux's MAC with the bits of NET_ONBOARD_MAC_FLIP inverted, and
    0 while Linux's MAC is 0, an expression of 48 bits: 02:25:a3:00:00:01
    gives fe:da:5c:ff:ff:fe. The shared path's transmit classifier and the
    slots' headers both take it from here, so both have the case of 0
    alike."""
    return Mux(mac == 0, 0, mac ^ NET_ONBOARD_MAC_FLIP)
