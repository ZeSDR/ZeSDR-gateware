#
# receive_store.py: ReceiveStore, the slots' frames from the wire kept whole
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
# The slots' receive store: every frame of the wire arrives on slots_rx, which
# never waits (ARCH-008); a frame claimed for a slot with right checksums is
# kept whole, every other forgotten at its last word (IF-004, ARCH-012,
# ARCH-070). A FrameGate keeps every word out while no slot has a port, so that
# the memory is not written (RES-002). Each claimed frame that is not kept is
# one event for its slot's count, the checksum before the room (LOSS-001).

from migen import If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_gate import FrameGate
from bitqan.common.frame_queue import FrameQueue
from bitqan.net.frame import NET_CSUM_NONE, frame
from bitqan.slots.layouts import (SLOT_RX_CHECKSUM, SLOT_RX_DROPPED, event_index,
                                  slots_event)

# The store's memory and the frames that may wait in it (the system
# design's stores).
SLOT_STORE_WORDS = 4096
SLOT_STORE_FRAMES = 64


class ReceiveStore(LiteXModule):
    """The wire's frames for the slots, kept whole or forgotten.

    Streams:
      sink    net.frame, arriving: slots_rx. `ready` is the constant 1;
              `error`, `length`, `slot` and `csum` are read with the last
              word.
      source  net.frame, whole: the kept frames, headers included, with
              `length` and `slot`; `csum` and `fill` are 0. Registered.
      event   slots_event, the bank's input `store`: one a claimed frame
              not kept, for rx_checksum or rx_dropped. From a register.
    Signals:
      listening  in: some slot has a port, from SlotRegisters.
    Registers: none. Clock domain: sys.
    """

    def __init__(self):
        """Builds the store."""
        self.sink = stream.Endpoint(frame)
        self.source = stream.Endpoint(frame)
        self.event = stream.Endpoint(slots_event)
        self.listening = Signal()

        # The gate, read with a frame's first word (RES-002), then the
        # lean frame queue (ARCH-071). `csum` and `fill` are not kept.
        # The sink's `ready` is the constant 1 (ARCH-008): the gate and
        # the queue take every word.
        self.gate = FrameGate(frame)
        self.queue = FrameQueue(frame, SLOT_STORE_WORDS, SLOT_STORE_FRAMES)
        self.comb += [
            self.sink.connect(self.gate.sink, omit={"ready"}),
            self.sink.ready.eq(1),
            self.gate.allow.eq(self.listening),
            self.gate.source.connect(self.queue.sink, omit={"csum", "fill"}),
            self.queue.source.connect(self.source),
        ]

        # ARCH-070: a claimed frame whose checksums are wrong is
        # forgotten; one with `error` is not the slots' and is forgotten
        # by the queue itself.
        wrong = Signal()
        self.comb += [
            wrong.eq(self.sink.csum == NET_CSUM_NONE),
            self.queue.discard.eq(self.gate.source.valid & self.gate.source.last & wrong),
        ]

        # The event of a claimed frame not kept, from its last word: the
        # checksum counts before the room.
        last = Signal()
        lost = Signal()
        self.comb += [
            last.eq(self.sink.valid & self.sink.last & ~self.sink.error),
            lost.eq(self.gate.dropped | self.queue.dropped),
        ]
        self.sync += [
            self.event.valid.eq(last & (wrong | lost)),
            If(wrong,
                self.event.index.eq(event_index(self.sink.slot, SLOT_RX_CHECKSUM)),
            ).Else(
                self.event.index.eq(event_index(self.sink.slot, SLOT_RX_DROPPED)),
            ),
        ]
        self.comb += self.event.amount.eq(1)
