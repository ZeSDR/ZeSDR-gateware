#
# stream_crossing.py: StreamCrossing, a stream into another clock domain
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
# The library's StreamCrossing: a shell over LiteX's
# stream.ClockDomainCrossing with its options fixed, its own reset part
# (ARCH-031) and its row of the crossings' list.
#
#   buffered         on:  the source side is registered (IF-002)
#   with_common_rst  off: upstream's is an OR in front of two reset
#                         synchronisers (CDC-002)
#   with_rst_gating  off: the shell's reset part gates both sides
#
# The reset part: each domain's reset net crosses into the other domain as
# a level once per pair of domains, in the pair's ResetLevels, which every
# shell of the pair takes (CDC-004, ARCH-084); in each domain a
# register takes that level, and the domain's own reset, whose reset value
# it is, holds it high as well. That register resets the side's pointers
# and, while it is high, the side neither takes nor offers a word.
#
# The sink's `ready` is a register (ARCH-062): high when the memory held
# at most depth - 2 words in the clock before, by the write pointer and
# the synchronised read pointer, which upstream's queue keeps. A word
# written in that clock still finds a place, and a read seen late only
# keeps `ready` low a clock longer: the crossing says full one place
# early, and holds depth - 1 words.
#
# Besides: each side sees the other's reset only if it lasts long enough.
# A domain's reset must last at least STREAM_RESET_CLOCKS clocks of the
# slower of the two domains, so that the other side sees it, resets its
# pointer, and the pointer's crossing shows the reset value before the
# first side is released (ARCH-005, ARCH-024).

from functools import reduce
from operator import xor

from migen import Cat, Module, ResetInserter, Signal
from migen.genlib.cdc import GrayCounter, MultiReg
from litex.soc.interconnect import stream

from bitqan.common.crossing_list import CrossingRow
from bitqan.common.module_tree import children, specials
from bitqan.common.queue import set_memory_kind

# The shortest reset of either domain, in clocks of the slower domain.
STREAM_RESET_CLOCKS = 6

# The marks a word carries through the memory beside its layout.
STREAM_MARK_BITS = 2     # first and last


def _one(found, what):
    """The one item of `found`, a list of upstream's internals of one
    kind; a RuntimeError naming `what` if there is not exactly one, so
    that a change of upstream's structure stops the build."""
    if len(found) != 1:
        raise RuntimeError(f"StreamCrossing: {len(found)} {what}, one expected (upstream changed?)")
    return found[0]


class StreamCrossing(Module):
    """A stream into another domain: every word, once and in order, with
    back-pressure. Not a store: a Queue beside it gives depth.

    Parameters:
        layout:  the stream's EndpointDescription (payload and parameters).
        cd_from: the domain of `sink`.
        cd_to:   the domain of `source`.
        depth:   words, a power of two, 4 or more, of which depth - 1
                 hold words: 4 for a word now and then, 8 for a word every
                 clock.
        levels:  the pair's ResetLevels: each domain's reset as a level in
                 the other, crossed once for every shell of the pair.

    Streams:
        sink (layout, in, cd_from): ready, a register, is low while the
            memory may hold depth - 1 words or the crossing is in reset.
        source (layout, out, cd_to): registered.

    No register. Clock domains: cd_from and cd_to, each reset by its own
    reset and the other's. `crossing` is its row of the list; the reset
    levels are rows of `levels`.
    """

    def __init__(self, layout, cd_from, cd_to, depth, levels):
        """Builds the crossing; the parameters are the class's."""
        if levels.pair != {cd_from, cd_to}:
            raise ValueError(f"reset levels of {sorted(levels.pair)} for a crossing from "
                             f"{cd_from!r} to {cd_to!r}")
        self.sink = sink = stream.Endpoint(layout)
        self.source = source = stream.Endpoint(layout)
        bits = len(sink.payload.raw_bits()) + len(sink.param.raw_bits()) + STREAM_MARK_BITS
        self.crossing = CrossingRow("stream", cd_from, cd_to, bits)

        # Upstream's dual-clock queue, its pointers reset per side by the
        # shell's registers.
        # Its memory in LUT RAM.
        cdc = stream.ClockDomainCrossing(layout, cd_from, cd_to, depth=depth, buffered=True)
        set_memory_kind(cdc, "lut")
        self.submodules.cdc = cdc = ResetInserter([cd_from, cd_to])(cdc)

        # Each side's pointers reset by a register: its own reset (the
        # register's reset value) and, behind the pair's synchroniser, the
        # other's (CDC-004: one crossed copy for every shell).
        held_from = Signal(reset=1)
        held_to = Signal(reset=1)
        sync_from = getattr(self.sync, cd_from)
        sync_to = getattr(self.sync, cd_to)
        sync_from += held_from.eq(levels.level[cd_from])
        sync_to += held_to.eq(levels.level[cd_to])
        self.comb += [
            getattr(cdc, "reset_" + cd_from).eq(held_from),
            getattr(cdc, "reset_" + cd_to).eq(held_to),
        ]

        # The sides, stopped while held: from registers only, so the
        # boundary stays registered (IF-002). The other side's pointer
        # may show its reset value a clock before the register is high;
        # upstream's output register (`buffered`) offers what that lets
        # through a clock later, when the register holds it back.
        ready = self._room(cdc, depth, sync_from)
        self.comb += [
            sink.connect(cdc.sink, omit={"valid", "ready"}),
            cdc.sink.valid.eq(sink.valid & ready & ~held_from),
            sink.ready.eq(ready & ~held_from),
            cdc.source.connect(source, omit={"valid", "ready"}),
            source.valid.eq(cdc.source.valid & ~held_to),
            cdc.source.ready.eq(source.ready & ~held_to),
        ]

    def _room(self, cdc, depth, sync_from):
        """The sink's `ready` as a register of the sending side: at most
        depth - 2 words in the memory in the clock before, by upstream's
        write pointer and its copy of the read pointer in the sending
        domain (the file's comment).

        cdc:       the ClockDomainCrossing, upstream's.
        depth:     the memory's words.
        sync_from: the sending domain's synchronous statements.
        Returns the register."""
        # Upstream's two pointers: its queue's write counter, and the
        # synchroniser's output of the read pointer, in Gray code. They
        # are upstream's internals, found by their kind: exactly one of
        # each, or the build stops, naming what it did not find.
        queue = _one([m for _, m in children(cdc) if isinstance(m, stream.AsyncFIFO)],
                     "AsyncFIFO in the ClockDomainCrossing")
        inner = queue.fifo.fifo
        to_read = _one([special for special in specials(inner)
                        if isinstance(special, MultiReg) and special.odomain == "read"],
                       "write pointer's MultiReg into the read domain")
        produce = _one([m for _, m in children(inner)
                        if isinstance(m, GrayCounter) and m.q is to_read.i],
                       "write GrayCounter in the AsyncFIFO")
        consumed = _one([special.o for special in specials(inner)
                         if isinstance(special, MultiReg) and special.odomain == "write"],
                        "read pointer's MultiReg into the write domain")

        # The read pointer in binary, each bit the parity of the Gray
        # bits above it; the words held, the pointers' difference.
        bits = len(consumed)
        binary = Cat(*[reduce(xor, [consumed[j] for j in range(k, bits)])
                       for k in range(bits)])
        held = Signal(bits)
        ready = Signal()
        self.comb += held.eq(produce.q_binary - binary)
        sync_from += ready.eq(held <= depth - 2)
        return ready
