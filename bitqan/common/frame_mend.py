#
# frame_mend.py: FrameMend, frames ended when their source goes away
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
# The library's FrameMend: behind a stream crossing that brings frames of the
# "starting" kind out of a clock that can stop or be reset (the radio's), it
# ends the frame that was open when the source went away and passes nothing of
# a frame whose start was lost (ARCH-008, ARCH-029). One component for the
# three users of the radio's samples.
#
# Two registers of the stream's width: `waiting`, which takes the sink's
# word in every clock the sink is ready, and `stage`, the source. The
# sink's `ready` comes from registers (IF-002), so a word with `begin`
# inside an open frame has been taken before the mend knows it must first
# send the closing word: that word stays in `waiting` while `stage` makes
# the closing word on its flip-flops' synchronous reset and set, and
# follows it. Where the sink behind the mend never waits, its `ready` the
# constant 1 (ARCH-008), every word passes through `waiting` into `stage`:
# two clocks. Where it may hold the mend, `waiting` is also the full
# stage's second rank: a word goes straight into `stage` while it can,
# into `waiting` while `stage` is held, and `stage` selects between the
# two: one clock.
#
# The closing word carries `last` and `error` and zeros in every other
# field: its frame is bad and is forgotten by its user's queue.

from migen import If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

# The payload fields a mended stream must have.
MEND_FIELDS = {"begin", "error"}


def _word(endpoint):
    """The signals of an endpoint that go with the word: `first`, `last`,
    the payload and the parameters."""
    return [endpoint.first, endpoint.last] + endpoint.payload.flatten() + endpoint.param.flatten()


class FrameMend(LiteXModule):
    """Ends the frame that was open when its source went away, and passes
    nothing of a frame whose start was lost.

    Streams:  `sink` and `source`, both of `layout`, a frame stream of the
              starting kind with the payload bit `begin`. `sink.ready` comes
              from registers; the sink is never held longer than the source
              holds, but for one clock behind each closing word. `source`
              carries whole frames, or frames ended by a word with `last`
              and `error`; a register, `stage`.
    Signals:  `alive` (in): the source's clock runs and its domain is out
              of reset (the record `mode`). Its fall ends an open frame;
              its level cuts nothing.
              `cut` (out): a register, high in the clock in which a closing
              word is first offered at `source`: a frame was ended here, for
              its user's counter.
    Registers: none.
    Clock domains: one, the receiving domain (`sys`, renamed by its user
              where needed).

    A frame is open from the clock its word with `begin` is taken at the
    sink until its word with `last` is taken. While a frame is open, the
    fall of `alive`, or a word with `begin`, ends it with one closing word.
    While none is open, words without `begin` are taken and discarded.

    layout:   the stream's EndpointDescription; its payload holds `begin`
              and `error`.
    may_hold: the sink behind `source` may hold it: a word goes into `stage`
              from the sink or from `waiting`, one clock. False: it never
              does, its `ready` is the constant 1 (ARCH-008), and every
              word passes `waiting` and `stage`, two clocks, with no
              selection between them. A word held there is lost.
    """

    def __init__(self, layout, may_hold):
        """Builds the mend; the arguments are the class's. Raises
        ValueError for a layout without `begin` or `error`."""
        if not MEND_FIELDS <= {name for name, *_ in layout.payload_layout}:
            raise ValueError(f"FrameMend: the payload needs {sorted(MEND_FIELDS)}")
        self.sink = sink = stream.Endpoint(layout)
        self.source = stage = stream.Endpoint(layout)
        self.alive = Signal()
        self.cut = Signal()

        # The two registers' words are datapath and have no reset
        # (RST-001); their `valid` has.
        waiting = stream.Endpoint(layout)
        for signal in _word(waiting) + _word(stage):
            signal.reset_less = True

        # The state beside the words: a frame open among the words taken; a
        # closing word owed in front of the waiting word, or alone; one owed
        # behind it; `alive` a clock before.
        is_open = Signal()
        owed = Signal()
        after = Signal()
        alive_before = Signal()
        fall = Signal()
        self.sync += alive_before.eq(self.alive)
        self.comb += fall.eq(alive_before & ~self.alive)

        # The sink, ready from registers alone: `waiting` is empty, or, where
        # every word passes through it, it moves on in this clock. `waiting`
        # takes the sink's word in every clock the sink is ready.
        self.comb += sink.ready.eq(~(waiting.valid & (1 if may_hold else owed)))
        self.sync += If(sink.ready, [w.eq(s) for w, s in zip(_word(waiting), _word(sink))])

        # The word taken: whether it passes, whether a closing word goes in
        # front of it (a `begin` inside an open frame), whether a frame is
        # open behind it, and whether the fall of `alive` ends that frame.
        taken = Signal()
        passes = Signal()
        begins_inside = Signal()
        open_behind = Signal()
        fall_closes = Signal()
        self.comb += [
            taken.eq(sink.valid & sink.ready),
            passes.eq(taken & (sink.begin | is_open)),
            begins_inside.eq(taken & sink.begin & is_open),
            open_behind.eq(Mux(passes, ~sink.last, is_open)),
            fall_closes.eq(fall & open_behind),
        ]

        # What `stage` takes, first match: the closing word owed; the waiting
        # word; the closing word in front of the word taken now, which waits;
        # where the sink behind may hold, the word taken now. `free`: the
        # stage's word is gone or leaves in this clock.
        free = Signal()
        close = Signal()
        moves = Signal()
        direct = Signal()
        self.comb += [
            free.eq(~stage.valid | stage.ready if may_hold else 1),
            close.eq(free & (owed | (begins_inside & ~waiting.valid))),
            moves.eq(free & ~owed & waiting.valid),
            direct.eq(free & ~owed & ~waiting.valid & passes & ~begins_inside if may_hold else 0),
        ]
        closing = [s.eq(0) for s in _word(stage)] + [stage.last.eq(1), stage.error.eq(1)]
        loads = [s.eq(w) for s, w in zip(_word(stage), _word(waiting))]
        if may_hold:
            loads = [s.eq(Mux(waiting.valid, w, i))
                     for s, w, i in zip(_word(stage), _word(waiting), _word(sink))]
        self.sync += If(free,
            stage.valid.eq(close | moves | direct),
            If(close, *closing).Else(*loads),
        )
        self.sync += self.cut.eq(close)

        # The state for the next clock. A word that passes and does not go
        # straight into `stage` waits; a closing word owed in front of it is
        # owed until `stage` takes it; one owed behind the waiting word is
        # owed in front of what follows once that word has moved on; the
        # fall of `alive` owes one behind the frame's last word taken.
        into_waiting = Signal()
        stays = Signal()
        self.comb += [
            into_waiting.eq(passes & ~direct),
            stays.eq(waiting.valid & ~moves),
        ]
        self.sync += [
            is_open.eq(open_behind & ~fall),
            waiting.valid.eq(into_waiting | stays),
            after.eq(Mux(into_waiting, fall_closes, stays & (after | fall_closes))),
            owed.eq((owed & ~close) | (begins_inside & ~close) | (moves & after)
                    | (fall_closes & ~into_waiting & ~stays)),
        ]
