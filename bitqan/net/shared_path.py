#
# shared_path.py: SharedPath, the shared path's block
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
# The shared path: the block that decides each frame's way between the wire,
# Linux and the slots, and shares the wire between Linux and the slots. It
# joins its modules and has no logic of its own; all of it is in `sys`, and it
# holds no crossing.
#
#   wire_rx  -> ReceiveClassifier -> linux_rx, slots_rx
#   linux_tx -> TransmitClassifier -> LinuxStore -> local_rx
#                                                -> WireArbiter <- slots_tx
#                                                   WireArbiter -> wire_tx
#   station, claims -> the classifiers; Registers -> identity

from migen import Record
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net import frame as net
from bitqan.net.arbiter import WireArbiter
from bitqan.net.classify_rx import ReceiveClassifier
from bitqan.net.classify_tx import TransmitClassifier
from bitqan.net.linux_store import LinuxStore
from bitqan.net.registers import Registers


class SharedPath(LiteXModule):
    """The shared path's block, the one object `bitqan/system` makes of
    `bitqan/net`.

    Streams, all of `net.frame`:
              `wire_rx`   in, arriving, from the Ethernet port; never waits.
              `linux_rx`  out, arriving, to Linux's MAC; never waits.
              `slots_rx`  out, arriving, to the UDP slots; never waits.
              `linux_tx`  in, arriving, from Linux's MAC; may wait.
              `slots_tx`  in, whole, from the UDP slots.
              `local_rx`  out, whole, to the UDP slots: Linux's frames for
                          a slot on the board, with `length` and `slot`.
              `wire_tx`   out, wire, to the Ethernet port.
    Records:  `station` (`net.station`, in, from Linux's MAC), `claims`
              (`net.claims`, in, from the slots), `identity`
              (`net.identity`, out, to the slots).
    Registers: the block `net`, its module `registers`, handed to the top
              level in `register_blocks` and left out of this block's own
              collection; its counts' bus is `registers.bank.bus`.
    Clock domains: one, `sys`. `upstream_crossings` is empty.
    """

    autocsr_exclude = {"registers"}

    def __init__(self):
        """Builds the block; it has no parameter."""
        self.wire_rx = stream.Endpoint(net.frame)
        self.linux_rx = stream.Endpoint(net.frame)
        self.slots_rx = stream.Endpoint(net.frame)
        self.linux_tx = stream.Endpoint(net.frame)
        self.slots_tx = stream.Endpoint(net.frame)
        self.local_rx = stream.Endpoint(net.frame)
        self.wire_tx = stream.Endpoint(net.frame)
        self.station = Record(net.station)
        self.claims = Record(net.claims)
        self.upstream_crossings = []

        # The modules, and the register block handed over (ARCH-080).
        self.registers = registers = Registers()
        self.register_blocks = {"net": registers}
        self.receive = receive = ReceiveClassifier()
        self.transmit = transmit = TransmitClassifier()
        self.store = store = LinuxStore()
        self.arbiter = arbiter = WireArbiter()
        self.identity = registers.identity

        # Receive: the wire to both stores, the events to the bank.
        self.comb += [
            self.wire_rx.connect(receive.sink),
            receive.linux.connect(self.linux_rx),
            receive.slots.connect(self.slots_rx),
            receive.event.connect(registers.events["rx"]),
            receive.station.eq(self.station),
            receive.claims.eq(self.claims),
            receive.mac.eq(registers.mac),
            receive.mac_set.eq(registers.mac_set),
            receive.ip.eq(registers.ip),
            receive.ip_set.eq(registers.ip_set),
            receive.port_frame_max.eq(registers.port_frame_max),
            receive.linux_frame_max.eq(registers.linux_frame_max),
            registers.station_mac.eq(self.station.mac),
        ]

        # Transmit: Linux's frames through the classifier into the store,
        # its ways to the slots and to the arbiter, the slots' frames to
        # the arbiter, the arbiter to the wire.
        self.comb += [
            self.linux_tx.connect(transmit.sink),
            transmit.source.connect(store.sink),
            transmit.claims.eq(self.claims),
            transmit.onboard_mac.eq(registers.onboard_mac),
            transmit.mac_set.eq(registers.mac_set),
            transmit.linux_frame_max.eq(registers.linux_frame_max),
            store.local.connect(self.local_rx),
            store.event.connect(registers.events["tx"]),
            store.wire.connect(arbiter.linux),
            self.slots_tx.connect(arbiter.slots),
            arbiter.source.connect(self.wire_tx),
            arbiter.slots_burst.eq(registers.slots_burst),
            arbiter.linux_burst.eq(registers.linux_burst),
        ]
