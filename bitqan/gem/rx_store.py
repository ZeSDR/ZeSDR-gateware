#
# rx_store.py: RxStore, the wire's frames for Linux kept whole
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
# Linux's MAC's RxStore: Linux's receive store, the one place a frame from the
# wire for Linux is stored whole (ARCH-010). Its sender cannot wait, so its
# sink's `ready` is the constant 1 (ARCH-008) and nobody asks the queue for
# room (IF-004): the queue keeps or forgets each frame at its last word. A
# frame that is bad or not for Linux comes with `error` and leaves no trace and
# no count here; it has its outcome at the shared path (ARCH-011, ARCH-012).
# While receive is disabled a frame is dropped whole in front of the queue, so
# the store stands while the interface is down.

from migen import Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_gate import FrameGate
from bitqan.common.frame_queue import FrameQueue
from bitqan.net import frame as net

# The store: words and frames that may wait (the system design's stores),
# in the lean form of 34 bits a word (ARCH-071).
GEM_RX_STORE_SIZE = 4096
GEM_RX_STORE_FRAMES = 64


class RxStore(LiteXModule):
    """Keeps the wire's frames for Linux whole until the DMA takes them.

    Streams, all in sys:
      sink    net.frame, arriving: `linux_rx`; facts `length`, `csum` and
              `error` with the last word. `ready` is the constant 1.
      source  net.frame, whole: the frames kept, in order, without a gap,
              the facts with every word; a register stage.
    Signals:
      enable    in, rx_control.enable: read with a frame's first word.
      overrun   out, a pulse a clock after the last word of a frame for
                Linux that found no room.
      disabled  out, a pulse a clock after the last word of a frame for
                Linux that came while receive was disabled.
    Registers: none of the bus. Clock domain: sys.
    """

    def __init__(self):
        """Builds the store."""
        self.sink = sink = stream.Endpoint(net.frame)
        self.source = stream.Endpoint(net.frame)
        self.enable = Signal()
        self.overrun = Signal()
        self.disabled = Signal()

        # ARCH-008: the sink never waits; the gate and the queue never
        # hold it, so its `ready` is a constant and not theirs.
        self.gate = gate = FrameGate(net.frame)
        self.comb += [
            sink.connect(gate.sink, omit={"ready"}),
            sink.ready.eq(1),
            gate.allow.eq(self.enable),
        ]

        # The queue: every word that passes the gate; a frame with `error`
        # at its last word is forgotten, so is one that finds no room.
        self.queue = queue = FrameQueue(net.frame, GEM_RX_STORE_SIZE, GEM_RX_STORE_FRAMES)
        self.comb += [
            gate.source.connect(queue.sink),
            queue.source.connect(self.source),
        ]

        # The two losses, only of frames for Linux (no `error`), each a
        # register a clock after the frame's last word.
        self.sync += [
            self.disabled.eq(gate.dropped & ~sink.error),
            self.overrun.eq(queue.dropped & ~queue.sink.error),
        ]
