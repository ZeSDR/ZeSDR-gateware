#
# queue.py: Queue, words waiting in order behind a registered read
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
# The library's Queue: LiteX's stream.SyncFIFO and the full register stage,
# joined once, so that no block reads a memory without a register (IF-002). The
# memory's kind is the user's decision of its budget (RES-001); `level` is the
# queue's one reserve interface (IF-004).
#
# The kind of memory is not left to Vivado: every memory of the library carries
# Vivado's attribute RAM_STYLE, set by set_memory_kind(), which LiteX writes in
# front of the memory's declaration.

from migen import If, Memory, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common import module_tree

# The kinds of memory, each to its SyncFIFO's `buffered`: "lut" is read
# without a clock (LUT RAM), "block" with the clock (block RAM).
QUEUE_MEMORIES = {"lut": False, "block": True}

# The kinds of memory as Vivado's attribute RAM_STYLE names them.
QUEUE_RAM_STYLE = "ram_style"
QUEUE_RAM_STYLES = {"lut": "distributed", "block": "block"}

# The smallest depth at which SyncFIFO is a memory and not a register.
QUEUE_DEPTH_MIN = 2

# The words a queue holds beyond its memory, at most: the stage's two and
# a block RAM's read register.
QUEUE_BEYOND_MEMORY = 3


def memories(module):
    """Every memory of a module and of the modules below it, before the
    module is finalised.

    module: a Migen module, not finalised.
    Returns a list of Migen's Memory."""
    found = [s for s in module_tree.specials(module) if isinstance(s, Memory)]
    for _, child in module_tree.children(module):
        found += memories(child)
    return found


def set_memory_kind(module, memory):
    """Makes every memory of a module, or one memory, the kind asked:
    Vivado's attribute RAM_STYLE on it.

    module: a Migen module, not finalised, or a Memory.
    memory: "lut" or "block".
    Raises ValueError for another kind."""
    if memory not in QUEUE_RAM_STYLES:
        raise ValueError(f"memory {memory!r} is not one of {sorted(QUEUE_RAM_STYLES)}")
    for found in [module] if isinstance(module, Memory) else memories(module):
        found.attr = {(QUEUE_RAM_STYLE, QUEUE_RAM_STYLES[memory])}


class Queue(LiteXModule):
    """Words waiting in order in one clock domain, the output registered.

    Streams:  `sink` and `source`, both of `layout`. `sink.ready` is low
              while the memory is full; `source` is the full register
              stage's, so both sides are registers.
    Signals:  `level` (out): the words the queue holds, in its memory, its
              read register and its stage, a register: the reserve
              interface (IF-004). A sender that cannot be held asks
              before a frame's first word whether `depth` less `level`
              holds the frame.
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).

    layout: the stream's layout; payload, parameters and `last` are stored.
    depth:  the words of the memory, at least QUEUE_DEPTH_MIN.
    memory: "lut" or "block", with no default (RES-001).
    """

    def __init__(self, layout, depth, memory):
        """Builds the queue; the arguments are the class's. Raises
        ValueError for an unknown memory or a depth below the least."""
        # Refuse a memory kind or a depth the queue does not have.
        if memory not in QUEUE_MEMORIES:
            raise ValueError(f"Queue: memory {memory!r} is not one of {sorted(QUEUE_MEMORIES)}")
        if depth < QUEUE_DEPTH_MIN:
            raise ValueError(f"Queue: a depth of {depth} is below {QUEUE_DEPTH_MIN}")

        # Upstream's queue: its memory read without or with the clock, and
        # of the kind asked.
        self.fifo = stream.SyncFIFO(layout, depth, buffered=QUEUE_MEMORIES[memory])
        set_memory_kind(self.fifo, memory)

        # IF-002: the full register stage behind the memory. Its forward
        # register is the memory's only load, so that Vivado can take it
        # into a block RAM as the output register.
        self.stage = stream.Buffer(layout, pipe_valid=True, pipe_ready=True)
        self.comb += self.fifo.source.connect(self.stage.sink)

        # The queue's interface.
        self.sink = self.fifo.sink
        self.source = self.stage.source

        # `level`: the words taken at the sink less those that left at the
        # source, so that the stage's words count as the memory's do
        # (IF-004: room has one meaning).
        self.level = Signal(max=depth + QUEUE_BEYOND_MEMORY + 1)
        taken = self.sink.valid & self.sink.ready
        left = self.source.valid & self.source.ready
        self.sync += If(taken & ~left,
            self.level.eq(self.level + 1),
        ).Elif(left & ~taken,
            self.level.eq(self.level - 1),
        )
