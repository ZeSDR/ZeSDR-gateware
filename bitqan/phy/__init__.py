#
# __init__.py: the Ethernet port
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
# The Ethernet port's block: frames between the RGMII pins and sys. It drives
# the board's PHY chip (the pins, the two clocks, MDIO), runs LiteEth's MAC
# core between the pins and two frame streams of sys, and lets a tool measure
# the link (the PHY's registers, the receive eye, the frame counts). One module
# a file, each in one clock domain (MOD-003); port.py's EthernetPort joins them
# and holds every crossing and LiteEth's core (ARCH-080):
#
#   clocks.py     RGMIIClocks: eth_rx from RXC, eth_tx from a PLL
#   rgmii_rx.py   RGMIIReceive (eth_rx): the receive lines as bytes
#   rgmii_tx.py   RGMIITransmit (eth_tx): bytes onto the transmit pins
#   mac.py        MAC (sys): wire_rx, and the frames' events
#   eye.py        EyeScan (sys): the receive delay and pairing, rgmii_rx_eye
#   mdio.py       MDIOMaster (sys): whole MDIO frames, the block mdio
#   setup.py      PHYSetup (sys): EEE advertised once after reset
#   counters.py   EthernetCounters (sys): the block eth_counters
#   port.py       EthernetPort: the eight joined
#   core.py       the one function that makes LiteEth's core
#   layouts.py    the block's own layouts and its constants
#
# Nothing of a board is here (MOD-002): the board's facts reach the port
# through BoardInterface, passed on by System unread.
