#
# __init__.py: the shared path, and the declarations of the network path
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
# The shared path's block, one module a file, all in sys. frame.py holds what
# the network path shares: the frame's layout, the network's records and
# constants. The Ethernet port, Linux's MAC and the UDP slots import it; this
# package imports none of them (ARCH-080). A block imports it as a name space:
# from bitqan.net import frame as net, then net.frame, net.station.
