#
# mac.py: the sys side of LiteEth's MAC core: wire_rx and the frames' events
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
# MAC: the register stage that makes the core's words wire_rx, and the three
# events of whole frames. The core itself is core.py's and EthernetPort's,
# since its two queues are crossings. All in sys.
#
# wire_rx never waits (ARCH-008): the shared path's sink drives its
# `ready` with the constant 1, and this module drives the core's with the
# constant 1, so that the core's receive queue is read in every clock. The
# forward stage's own `ready` is therefore never asked. wire_rx carries
# frames of 1 byte to any length: nothing in the port ends a frame but
# RX_CTL. A frame's verdict is in the lane of its last byte; `error` on
# wire_rx is the OR of the four lanes, each behind its `be`.
#
# wire_tx goes to the core's sink without passing this module (IF-002:
# no path through a module of the port lies between); the module watches
# its handshake. A frame counts as dropped when any of its words was taken
# while eth_tx was in reset: one forgotten whole, one whose head went out
# before the reset, one whose head was forgotten and whose rest went out
# behind it.

from functools import reduce
from operator import or_

from migen import If, Module, Record, Signal
from litex.soc.interconnect import stream

from bitqan.net import frame as net
from bitqan.phy.layouts import phy_words

# The handshake of wire_tx, as the module watches it.
MAC_WATCH = [("valid", 1), ("last", 1), ("ready", 1)]


class MAC(Module):
    """The core's sys side, in sys.

    Streams:
        sink (phy_words, in, sys): the core's source; `ready` is the
                   constant 1.
        wire_rx (net.frame, arriving, out, sys): received frames; never
                   waits; `length`, `slot`, `csum` and `fill` tied to 0.
                   Two frames' last words are at least two clocks apart.

    Signals (all in sys):
        watch (valid, last, ready; in): the handshake of wire_tx.
        tx_in_reset (1, in): eth_tx is in reset, as sys sees it (row 39).
        rx_good (1, out): high in the clock in which a frame's last word
                   leaves on wire_rx with `error` low.
        tx_frame (1, out): high in the clock after a frame's last word was
                   taken on wire_tx, a register.
        tx_dropped (1, out): with tx_frame, a word of that frame was taken
                   while tx_in_reset was high, a register.

    No register block. Clock domain: sys.
    """

    def __init__(self):
        """Builds the module; it has no parameters."""
        self.sink = sink = stream.Endpoint(phy_words)
        self.wire_rx = stream.Endpoint(net.frame)
        self.watch = Record(MAC_WATCH)
        self.tx_in_reset = Signal()
        self.rx_good = Signal()
        self.tx_frame = Signal()
        self.tx_dropped = Signal()

        # Step 1: the forward register stage, behind the core's queue's own
        # output register; the core's queue is read in every clock
        # (ARCH-008), so the stage's `ready` is never asked.
        self.submodules.stage = stage = stream.Buffer(net.frame, pipe_valid=True,
                                                      pipe_ready=False)
        lanes = [sink.error[lane] & sink.be[lane] for lane in range(len(sink.be))]
        self.comb += [
            sink.ready.eq(1),
            stage.sink.valid.eq(sink.valid),
            stage.sink.last.eq(sink.last),
            stage.sink.data.eq(sink.data),
            stage.sink.be.eq(sink.be),
            stage.sink.error.eq(reduce(or_, lanes)),
            stage.source.connect(self.wire_rx),
        ]

        # Step 2: a good frame's last word, from the stage's registers.
        self.comb += self.rx_good.eq(self.wire_rx.valid & self.wire_rx.last &
                                     (self.wire_rx.error == 0))

        # Steps 3 to 5: a frame taken on wire_tx, and whether a word of it
        # was taken while eth_tx was in reset; `spoiled` holds that until
        # the frame's last word.
        taken = Signal()
        spoiled = Signal()
        self.comb += taken.eq(self.watch.valid & self.watch.ready)
        self.sync += [
            self.tx_frame.eq(taken & self.watch.last),
            self.tx_dropped.eq(taken & self.watch.last & (spoiled | self.tx_in_reset)),
            If(taken & self.watch.last,
                spoiled.eq(0),
            ).Elif(taken & self.tx_in_reset,
                spoiled.eq(1),
            ),
        ]
