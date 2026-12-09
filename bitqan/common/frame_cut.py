#
# frame_cut.py: FrameCut, the source of frames that cannot wait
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
# The library's FrameCut: the sending half of ARCH-008, as FrameMend is the
# receiving half. A module makes a frame word by word, at a pace it does not
# choose, and offers it into one forward register, `out`, in front of a sink
# that may not take a word (a stream crossing, a queue used as a skid). One
# component for every such source, with one rule for what cannot be sent
# (LOSS-001):
#
#   a cut      a word of the open frame that finds `out` not free, or
#              `stop`, cuts the frame: one closing word is owed, `last`
#              and `error` with zeros in every other field. What the user
#              still offers of the frame is discarded, up to its next
#              word with `begin`.
#   a refused  a word with `begin` that finds `out` not free, or anything
#     start    still owed, starts no frame: the frame's words are
#              discarded, and one word is owed for it, `begin`, `last` and
#              `error` with zeros in every other field.
#
# What is owed goes into `out` while `out` is free, a cut's closing word
# first; while anything is owed no frame starts. A user behind a crossing
# counts its losses from the words in the stream; a user in its counter's
# own clock counts the pulses `cut` and `refused`. The sink never waits,
# and nothing of `out`'s `ready` reaches it (IF-002).

from migen import If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

# The refused starts owed at most, as words: a start refused while that
# many are owed pulses `refused` and owes no word.
FRAME_CUT_OWED_MOST = 15

# The payload fields every layout has, which the component writes on the
# words it owes.
FRAME_CUT_MARKS = {"begin", "error"}


class FrameCut(LiteXModule):
    """The source of a frame stream whose words cannot be held back: the
    user's frames through one forward register, and one rule for what
    does not fit.

    Streams:  `sink` (`layout`, in): the user's words, a frame's first
              with `begin` and its facts, its last with `last`. It never
              waits: `ready` is the constant 1 (ARCH-008).
              `source` (`layout`, out): the register `out`: whole frames,
              frames ended by a word with `last` and `error`, and the word
              of a refused start. Its `ready` is its sink's.
    Signals:  `stop` (in): the user gives the open frame up: it is cut.
              `open` (out): a register: a frame is open.
              `idle` (out): a register: no frame is open and nothing is
              owed.
              `cut` (out): a register, high for one clock: an open frame
              was cut.
              `refused` (out): a register, high for one clock: a start
              was refused.
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).

    layout: the stream's EndpointDescription; its payload holds `begin`
            and `error`.
    """

    def __init__(self, layout):
        """Builds the source; the argument is the class's. Raises
        ValueError for a layout without `begin` and `error`."""
        if not FRAME_CUT_MARKS <= {name for name, *_ in layout.payload_layout}:
            raise ValueError("FrameCut: the layout's payload needs `begin` and `error`")
        self.sink = stream.Endpoint(layout)
        self.source = stream.Endpoint(layout)
        self.stop = Signal()
        self.open = Signal()
        self.idle = Signal(reset=1)
        self.cut = Signal()
        self.refused = Signal()
        self.comb += self.sink.ready.eq(1)

        state = self._decide()
        self._state(state)
        self._out(state)

    def _decide(self):
        """What this clock does with the user's word and with what is
        owed. Returns a dict of the decisions and the owed state's
        registers."""
        sink, source = self.sink, self.source
        d = {name: Signal() for name in (
            "free", "owes", "starts", "passes", "cuts", "refuses", "closes", "repays")}
        d["close_owed"] = Signal()
        d["starts_owed"] = Signal(max=FRAME_CUT_OWED_MOST + 1)

        # `out` is free when it holds no word or its word is taken; what
        # is owed holds every start back.
        offered = sink.valid
        begins = offered & sink.begin
        self.comb += [
            d["free"].eq(~source.valid | source.ready),
            d["owes"].eq(d["close_owed"] | (d["starts_owed"] != 0)),
        ]

        # The user's word: a start, if `out` is free and nothing is owed;
        # a word of the open frame, if `out` is free and the frame is not
        # given up. The open frame is cut by `stop`, by its word that
        # finds `out` not free, or by a start in its middle.
        self.comb += [
            d["starts"].eq(begins & ~self.open & d["free"] & ~d["owes"]),
            d["refuses"].eq(begins & ~d["starts"]),
            d["passes"].eq(offered & ~sink.begin & self.open & ~self.stop & d["free"]),
            d["cuts"].eq(self.open & (self.stop | begins |
                                      (offered & ~sink.begin & ~d["free"]))),
        ]

        # What is owed, while `out` is free and no user word goes in: a
        # cut's closing word first, then the refused starts' words. A
        # start or a word of the open frame owes nothing.
        self.comb += [
            d["closes"].eq(d["free"] & d["close_owed"]),
            d["repays"].eq(d["free"] & ~d["close_owed"] & (d["starts_owed"] != 0)),
        ]
        return d

    def _state(self, d):
        """The open frame, what is owed and the pulses, each a register;
        `idle` from the state as it will be. A refused start is owed while
        fewer than FRAME_CUT_OWED_MOST are, or one leaves in its clock."""
        sink = self.sink
        open_next = Signal()
        close_next = Signal()
        starts_next = Signal(len(d["starts_owed"]))
        counts = d["refuses"] & ((d["starts_owed"] != FRAME_CUT_OWED_MOST) | d["repays"])
        self.comb += [
            open_next.eq((d["starts"] & ~sink.last) |
                         (self.open & ~d["cuts"] & ~(d["passes"] & sink.last))),
            close_next.eq((d["close_owed"] & ~d["closes"]) | d["cuts"]),
            starts_next.eq(d["starts_owed"] + counts - d["repays"]),
        ]

        # No start owed next: none counts, and none is owed or the one
        # owed is repaid. Read from the registers beside the decisions,
        # not from the sum, so that `idle` does not wait for the adder
        # behind them (ARCH-062).
        none_owed_next = Signal()
        self.comb += none_owed_next.eq(~counts & ((d["starts_owed"] == 0) |
                                                  ((d["starts_owed"] == 1) & d["repays"])))
        self.sync += [
            self.open.eq(open_next),
            d["close_owed"].eq(close_next),
            d["starts_owed"].eq(starts_next),
            self.idle.eq(~open_next & ~close_next & none_owed_next),
            self.cut.eq(d["cuts"]),
            self.refused.eq(d["refuses"]),
        ]

    def _out(self, d):
        """The register `out`: the user's word as it is; else an owed word,
        `last` and `error` with zeros in every other field, `begin` on a
        refused start's; else empty once its word left. Its word is
        datapath and has no reset, its `valid` has (RST-001)."""
        sink, source = self.sink, self.source
        word = [source.last] + source.payload.flatten() + source.param.flatten()
        given = [sink.last] + sink.payload.flatten() + sink.param.flatten()
        for signal in word:
            signal.reset_less = True

        # `valid`: a word taken, or an owed one, else empty once its word
        # left.
        self.sync += If(d["starts"] | d["passes"] | d["closes"] | d["repays"],
            source.valid.eq(1),
        ).Elif(source.ready,
            source.valid.eq(0),
        )

        # The word: loaded whenever `out` is free, chosen by what is owed
        # alone, a register, so that the user's decisions do not reach its
        # enable (ARCH-062). With something owed no user word goes in, so
        # the owed word is the one `valid` marks; with nothing owed the
        # user's word is, when one is taken, and a word loaded with
        # `valid` low is read by no one.
        self.sync += If(d["free"],
            If(d["owes"],
                *[signal.eq(0) for signal in word],
                source.last.eq(1),
                source.error.eq(1),
                source.begin.eq(~d["close_owed"]),
            ).Else(
                *[signal.eq(value) for signal, value in zip(word, given)],
            ),
        )
