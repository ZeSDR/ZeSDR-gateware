#
# limits.py: the network path's ceilings of a packet, as plain data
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
# The ceilings of net_mtu, net_linux_mtu and net_sdr_mtu, in bytes of an
# IP packet, each a constant of its own that depends on no other; and the
# three limits after reset. Plain data that imports nothing, so that the
# shared constants (bitqan/common/shared_constants.py, ARCH-098) take the
# SDR's ceiling from here, the one source of the number, without Migen;
# frame.py, the contract between the network path's blocks, gives them
# on to the blocks.

NET_PORT_PACKET_MAX = 9000
NET_LINUX_PACKET_MAX = 9000
NET_SDR_PACKET_MAX = 9000
NET_PACKET_RESET = 1500
