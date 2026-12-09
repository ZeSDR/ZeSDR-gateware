#
# waiting_frame_queue.py: WaitingFrameQueue, frames for a source that waits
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
# The library's WaitingFrameQueue: frames stored and forwarded for a source
# that can wait; nothing is dropped, the sink's `ready` falls while the queue
# is full (ARCH-013). Upstream's two queues, the full register stage behind
# them, and FrameQueue's lean form (ARCH-071).
#
# Where it departs from upstream (COMP-004): the queue builds
# packet.PacketFIFO's two queues itself: the words in stream.SyncFIFO with
# `buffered=True` (block RAM), the frames' records in a SyncFIFO read
# without a clock (LUT RAM), whose output may meet the selection of a
# frame's first word on its way to the stage. The sink side joins them as
# upstream does; the read side is FrameQueue's, read_frames().

from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_queue import lean_description, lean_strip, read_frames
from bitqan.common.queue import set_memory_kind


class WaitingFrameQueue(LiteXModule):
    """Frames stored and forwarded for a source that can wait: a frame is
    offered once its last word is in, with its parameters on every word;
    nothing is dropped.

    Streams:  `sink`, of `layout`: the parameters are read with a frame's
              last word; `ready` is low while either queue is full.
              `source`, of `layout`, a whole frame stream: the parameters
              valid with every word, the frame without a gap; registered.
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).
    Memories: the words in block RAM, read with the clock, its output
    register the stage's forward register; the records in LUT RAM.

    A frame longer than `depth` never completes and holds the sink for
    ever: the queue's user limits the length in front of it. A frame that
    ends bad carries that as a parameter; a FrameGate behind the queue
    drops it.

    layout: the stream's EndpointDescription, of lean_description()'s
            kind, as FrameQueue's: the memory holds `data` and the frame
            marks alone.
    depth:  the words of payload.
    frames: the whole frames whose first word has not gone into the
            stage: a frame's record leaves with its first word, so that
            the frame the reader has begun is not among them, as it is
            among FrameQueue's until its last word.
    """

    def __init__(self, layout, depth, frames):
        """Builds the queue; the arguments are the class's. Raises
        ValueError for a layout that has no lean form."""
        # The stream's two ends, and what the memories store of it.
        store = lean_description(layout)
        self.sink = stream.Endpoint(layout)
        self.source = stream.Endpoint(layout)
        stored = stream.Endpoint(store)
        self.comb += lean_strip(self.sink, stored)

        # Upstream's two queues: the words read with the clock (block RAM),
        # the frames' parameters without (LUT RAM).
        payload_names = {name for name, *_ in store.payload_layout}
        param_names = {name for name, *_ in store.param_layout}
        self.words = stream.SyncFIFO(stream.EndpointDescription(store.payload_layout), depth,
                                     buffered=True)
        self.facts = stream.SyncFIFO(stream.EndpointDescription(param_layout=store.param_layout),
                                     frames)
        set_memory_kind(self.words, "block")
        set_memory_kind(self.facts, "lut")

        # The sink side, as upstream joins it: the words go in while the
        # parameters have room, the parameters with the last word once the
        # words have room, and the sink waits for both.
        self.comb += [
            stored.connect(self.words.sink, keep=payload_names | {"last"}),
            stored.connect(self.facts.sink, keep=param_names),
            self.words.sink.valid.eq(stored.valid & self.facts.sink.ready),
            self.facts.sink.valid.eq(stored.valid & stored.last & self.words.sink.ready),
            stored.ready.eq(self.words.sink.ready & self.facts.sink.ready),
        ]

        # The read side, FrameQueue's: a frame's first word waits for its
        # parameters, read with it and kept for its other words.
        read_frames(self, self.words.source, self.facts.source, store, self.source)
