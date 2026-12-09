#
# payload_sender.py: PayloadSender, a payload given its format's header and
# stored whole for a slot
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
# The library's PayloadSender: the tail that every user of a slot which makes
# its payloads word by word has alike, written once (COMP-001): LiteX's
# Packetizer puts the header of the payload's Format in front (FMT-001), and
# the PayloadQueue behind it counts, sums, keeps the payload whole or forgets
# it (ARCH-018). Nothing of its own stands between the two: the queue's sink is
# a register stage, so a user's path through the Packetizer ends there
# (IF-002).

from litex.gen import LiteXModule
from litex.soc.interconnect import packet, stream

from bitqan.common.format_header import header
from bitqan.common.payload_queue import PAYLOAD_SINK, PayloadQueue


class PayloadSender(LiteXModule):
    """A payload with its format's header, stored whole for a slot.

    Streams:  `sink`, of `data` with the format's fields (but those
              reserved) as parameters: the payload's words, a whole frame
              stream, the fields read with its first word; it waits only
              for the Packetizer. `error` with the last word forgets the
              payload.
              `source`, of PAYLOAD_SOURCE: the payload with its header,
              whole and without a gap, `length` and `sum` covering both;
              the PayloadQueue's, registered.
    Signals:  `kept`, `dropped` (out): the PayloadQueue's pulses,
              registers, one clock each: a payload kept whole, a payload
              forgotten.
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).

    format: the payload's Format of format.py.
    depth:  the PayloadQueue's words.
    frames: the PayloadQueue's payloads that may wait whole.
    data:   the sink's words: PAYLOAD_SINK, or the same without `error`
            for a user that never gives a payload up.
    """

    def __init__(self, format, depth, frames, data=PAYLOAD_SINK):
        """Builds the sender; the parameters are the class's."""
        # The Packetizer on the format's header: the fields as the sink's
        # parameters, the words out as `data` has them.
        fields = header(format)
        self.packetizer = packet.Packetizer(
            stream.EndpointDescription(data.payload_layout, fields.get_layout()), data, fields)
        self.sink = self.packetizer.sink

        # The queue behind it, its sink a register stage that never waits;
        # a sink without `error` leaves the queue's at 0, so every payload
        # whole is kept.
        self.queue = PayloadQueue(depth, frames)
        self.comb += self.packetizer.source.connect(self.queue.sink)
        self.source = self.queue.source
        self.kept = self.queue.kept
        self.dropped = self.queue.dropped
