#
# headers.py: the 42 bytes of headers in front of a slot's payload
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
# A slot's frame on the wire and on the on-board link alike: LiteEth's
# descriptions of the Ethernet, IPv4 and UDP headers (mac_header,
# ipv4_header, udp_header of liteeth.common), used as they are and joined
# into one packet.Header, its fields prefixed eth_, ip_ and udp_. They are
# another standard's, so every number is in network order (FMT-002).
# The Wrap builds them with the one Packetizer, the Unwrap reads them with
# the one Depacketizer. The header's length is bitqan/net's
# NET_UDP_FRAME_HEADERS_SIZE, 42: a claimed frame has it whole.
#
#   offset  field                   offset  field
#   0       eth_target_mac          22      ip_ttl
#   6       eth_sender_mac          23      ip_protocol
#   12      eth_ethernet_type       24      ip_checksum
#   14      ip_version, ip_ihl      26      ip_sender_ip
#   15      (type of service: 0)    30      ip_target_ip
#   16      ip_total_length         34      udp_src_port
#   18      ip_identification       36      udp_dst_port
#   20      ip_flags_offset         38      udp_length
#                                   40      udp_checksum

from liteeth.common import (ipv4_header, ipv4_header_length, mac_header, udp_header,
                            udp_header_length)
from litex.soc.interconnect.packet import Header, HeaderField

# The UDP header's bytes: what a datagram's UDP length is more than its
# payload's.
SLOT_UDP_HEADER_SIZE = udp_header_length

# The IPv4 and UDP headers in an IP packet's bytes: what a payload's length
# is less than its packet's. Software gets it as SLOT_UDP_HEADERS.
SLOT_UDP_HEADERS_SIZE = ipv4_header_length + SLOT_UDP_HEADER_SIZE

# What every slot's frame sends in two of IPv4's fields: the time to live,
# and the flags with "do not fragment".
SLOT_IP_TTL = 64
SLOT_IP_FLAGS = 0x4000


def join(parts):
    """Headers one behind the other, as one header.

    parts: (prefix, packet.Header) pairs, in the order they are sent.
    Returns a packet.Header whose fields are the parts' fields, each named
    with its part's prefix and an underscore and moved by the lengths of
    the parts in front of it; its length is the parts' lengths together.
    The fields keep network order (swap_field_bytes), as LiteEth's."""
    fields, offset = {}, 0
    for prefix, header in parts:
        # Each field of the part, behind the parts before it.
        for name, field in header.fields.items():
            fields[f"{prefix}_{name}"] = HeaderField(offset + field.byte, field.offset,
                                                     field.width)
        offset += header.length
    return Header(fields, offset, swap_field_bytes=True)


# The joined header of a slot's frame.
slot_header = join([("eth", mac_header), ("ip", ipv4_header), ("udp", udp_header)])
