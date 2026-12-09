#
# player.py: the IQ stream's player, packets to the port at their instants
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
# The IQ stream's player: each packet's sets given to the data port from the
# packet's instant on, one set an instant, and what is late dropped
# (REQ-IQ-003, REQ-IQ-005). It compares a packet's instant with sample_rx's
# time itself, in its own start (ARCH-025): a set is on sample_tx one clock
# after its instant's word of sample_rx. The head is a register, behind a
# backward and a forward stage at the sink. Whether the head of the next clock
# is due in the next tick is made a clock early into a register, `due_next`:
# the next tick's instant is one more than the last tick's, or two more in a
# tick (consecutive words carry consecutive times, ARCH-021), and the head of
# the next clock is the head or the word behind it, as the forward stage takes.
# So no compare stands in front of the start, and the start, the take, the
# head's `ready` and the stages stay within ARCH-062's limit. Whether the
# instant has passed is taken into a register in a tick and acted on in the
# next, so that a late packet expires a tick later than it is found late, and
# is dropped and counted.
#
# A packet for counter 0 starts in the tick after the packet before ended
# (`chain`), or, after a pause, with the 256th tick after it became the head,
# by when the read-ahead behind it has filled. `play` low drains everything;
# `live` says that the player is not drained, for the flush's handshake.

from migen import Cat, If, Mux, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.ready_first_stage import ReadyFirstStage
from bitqan.common.time_base import TIME_BITS
from bitqan.iqstream.layouts import plan, tx_set
from bitqan.rfic.layouts import sample_tx

# The ticks a packet for counter 0 waits after a pause, less one.
PLAYER_PRIME = 255

# The clocks in a row without a word after which Drain says it is done.
PLAYER_QUIET = 8


def instant_after(time, last, tick):
    """Whether `time` is the instant after `last`, or the one after that
    in a tick: `time` equals last + 1 + tick, modulo 2^64.

    The sum is not made. `time` less `last` less 1 is `time` plus `last`
    inverted, which must be `tick`: each bit of that sum, without its
    carry, is checked against the carry the bit below must bring, which,
    once the bits below have passed their checks, is made from that bit
    of the two values alone (an AND in bit 0, an OR above). Two checks
    are a function of six bits, one LUT, and the checks' AND follows, with
    no carry chain of the sum's in front (ARCH-062).

    time, last: values of TIME_BITS bits; tick: one bit.
    Returns: an expression of one bit.
    """
    # Each bit of time + ~last, without the carry into it, against what it
    # must be: `tick` in bit 0, else the carry out of the bit below.
    plain = [time[i] ^ ~last[i] for i in range(TIME_BITS)]
    checks = [plain[0] == tick, plain[1] == time[0] & ~last[0]]
    checks += [plain[i + 1] == time[i] | ~last[i] for i in range(1, TIME_BITS - 1)]

    # The checks two by two, each pair one LUT, and their AND.
    pairs = [checks[i] & checks[i + 1] for i in range(0, TIME_BITS, 2)]
    return Cat(*pairs) == 2**len(pairs) - 1


class Player(LiteXModule):
    """Gives the data port each packet's sets from its instant on.

    Streams:  `sink` (tx_set, in): from crossing 29, through a backward
              and a forward register stage; held until a packet's
              instant.
              `source` (sample_tx, out): registers; never waits; `valid` for
              one clock, the clock after a set was taken.
              `plan` (plan, out): registers; high in the clock a packet's
              first set is on `source`, with its sets and whether
              there are any.
    Signals:  `tick`, `now` (in): sample_rx's `valid` and `time`, straight
              from the port's registers; `now` is read in a tick only
              (ARCH-021).
              `between` (in): the data port's record `run`, a register:
              the port is between runs, the next word a run's first.
              `play` (in): from the flush, through crossing 31; low: drain.
              `live` (out): a register: the player is not drained.
              `played`, `late` (out): one clock each, from registers: a
              packet played to its last set; one expired or starved.
    Registers: none of software's.
    Clock domains: one, `sys`, renamed to the port's clock by IQStream.
    """

    def __init__(self):
        """Builds the player; it has no parameter."""
        self.sink = stream.Endpoint(tx_set)
        self.source = source = stream.Endpoint(sample_tx)
        self.plan = stream.Endpoint(plan)
        self.tick = Signal()
        self.now = Signal(TIME_BITS)
        self.between = Signal()
        self.play = Signal()
        self.live = Signal()
        self.played = Signal()
        self.late = Signal()

        # The stage at the sink, the library's ReadyFirstStage: its `ready`
        # a register (IF-002), its forward word the head, registers all
        # (ARCH-062).
        self.stage = ReadyFirstStage(tx_set)
        self.comb += self.sink.connect(self.stage.sink)
        head = self.stage.source

        # The next tick's instant: one more than the last tick's, `last`,
        # which is read from `now` in ticks (ARCH-021). While `play` is
        # low, and in a clock between runs without a tick, it is one less
        # than 0, so that the next word is a run's first, 0 (ARCH-022),
        # whatever the flush does with `play` between the runs.
        last = Signal(TIME_BITS, reset=2**TIME_BITS - 1)
        self.sync += If(~self.play | self.between & ~self.tick,
                        last.eq(2**TIME_BITS - 1)).Elif(self.tick, last.eq(self.now))

        # `last_valid`: `last` is the instant before the next tick's. A tick
        # takes it as `play` stands, so that a tick while `play` is low clears
        # it, and one with `play` sets it, `last` then the tick's time. Between
        # ticks it is set while the data port says the port is between runs:
        # the next word is a run's first, 0, as `last` one less than 0 says
        # (ARCH-022). So `now` is read in ticks alone (ARCH-021), and a word
        # offered in the clock `play` rises in a run that is open waits for the
        # next tick.
        last_valid = Signal()
        self.sync += If(self.tick, last_valid.eq(self.play)).Elif(self.between,
                                                                  last_valid.eq(1))

        # `due_next`: the head of the next clock is a timed packet's start
        # whose instant is the next tick's. That head is the forward
        # stage's word if the stage keeps it, else the word it takes; each
        # is compared, from registers and the backward stage's choice, and
        # the stage's `ready` chooses last, into a register, so that the
        # start is read from it with the tick and the state (ARCH-062);
        # nothing is due while `last` is not valid.
        def due_after(word):
            """Whether `word` begins a timed packet whose instant is the
            next tick's."""
            return word.valid & word.begin & ~word.at_once & instant_after(word.time, last,
                                                                           self.tick)

        due_next = Signal()
        self.sync += due_next.eq(last_valid & Mux(self.stage.forward.sink.ready,
                                                  due_after(self.stage.forward.sink),
                                                  due_after(head)))

        # Whether the head's instant has passed: the head's time less `now`
        # negative, as a number of 64 bits that wraps with the time: its
        # bit 63 is the two bits 63 and the borrow of the bits below, a
        # compare of 63 bits, so that no subtraction's carry chain of 64
        # bits stands in front of the register (ARCH-062); taken into a
        # register (below) and acted on in the next tick.
        passed = Signal()
        top = TIME_BITS - 1
        behind = Signal()
        self.comb += behind.eq(head.time[top] ^ self.now[top] ^ (head.time[:top] < self.now[:top]))

        # The state beside the machine: `chain`, a packet's last set was played
        # at the last tick; `priming` and `prime`, a head for counter 0
        # counting its ticks, and `prime_zero`, whether `prime` is 0, a
        # register set with it, so that no compare of `prime` stands in front
        # of the machine (ARCH-062); `quiet`, the clocks without a word in
        # Drain.
        chain = Signal()
        priming = Signal()
        prime = Signal(max=PLAYER_PRIME + 1, reset_less=True)
        prime_zero = Signal(reset_less=True)
        quiet = Signal(max=PLAYER_QUIET + 1)
        for signal in [source.tx, source.i0, source.q0, source.i1, source.q1, self.plan.sets,
                       self.plan.has_sets]:
            signal.reset_less = True

        # A timed start, the state Wait; a set taken in a tick, a packet
        # started, a packet ended; a packet expired or starved.
        due = Signal()
        waiting = Signal()
        take = Signal()
        starts = Signal()
        ends = Signal()
        late = Signal()
        self.comb += ends.eq(take & head.last)

        # A tick counts only while `play` is high: with `play` low the
        # player drains and plays nothing, also in the clock it falls.
        tick = Signal()
        self.comb += tick.eq(self.tick & self.play)

        # A head for counter 0 may start in a tick that follows on the
        # packet before, or once primed.
        primed = Signal()
        self.comb += primed.eq(tick & (chain | priming & prime_zero))

        self.fsm = fsm = FSM(reset_state="DRAIN")
        fsm.act("DRAIN",
            # Every word dropped; `live` falls once nothing has come for
            # PLAYER_QUIET clocks; with `play`, to Wait.
            If(self.play,
                NextValue(self.live, 1),
                NextValue(quiet, 0),
                NextState("WAIT"),
            ).Elif(head.valid,
                NextValue(quiet, 0),
            ).Elif(quiet != PLAYER_QUIET,
                NextValue(quiet, quiet + 1),
            ).Else(
                NextValue(self.live, 0),
            ),
        )
        fsm.act("WAIT",
            # A word without `begin` is what is left of a drained packet:
            # dropped. A timed head starts in the tick of its instant
            # (`due`, first) and expires in a tick after it; a head for
            # counter 0 starts when primed, and its first clock as the
            # head starts the priming.
            If(due,
                NextValue(priming, 0),
                If(~head.last, NextState("PLAY")),
            ).Elif(head.valid & head.begin & ~head.at_once,
                If(tick & passed,
                    late.eq(1),
                    NextState("DROP"),
                ),
            ).Elif(head.valid & head.begin,
                If(primed,
                    NextValue(priming, 0),
                    If(~head.last, NextState("PLAY")),
                ).Elif(~chain & ~priming,
                    NextValue(priming, 1),
                    NextValue(prime, PLAYER_PRIME),
                    NextValue(prime_zero, 0),
                ).Elif(tick & priming,
                    NextValue(prime, prime - 1),
                    NextValue(prime_zero, prime == 1),
                ),
            ),
        )
        fsm.act("PLAY",
            # A set in every tick; a tick without one starves the packet.
            If(tick,
                If(head.valid,
                    If(head.last, NextState("WAIT")),
                ).Else(
                    late.eq(1),
                    NextState("DROP"),
                ),
            ),
        )
        fsm.act("DROP",
            # Every word dropped up to and with a `last`.
            If(head.valid & head.last, NextState("WAIT")),
        )

        # `play` low drains from every state.
        for state in ("WAIT", "PLAY", "DROP"):
            fsm.act(state, If(~self.play, NextValue(priming, 0), NextState("DRAIN")))

        # A timed start: `due_next` in a tick with `play`, in Wait. A
        # start, a take and the head's `ready`, each `due` or'ed with the
        # rest of its condition.
        self.comb += waiting.eq(fsm.ongoing("WAIT"))
        start_rest, take_rest, ready_rest = Signal(), Signal(), Signal()
        self.comb += [
            due.eq(due_next & tick & waiting),
            start_rest.eq(waiting & head.valid & head.begin & head.at_once & primed),
            take_rest.eq(start_rest | fsm.ongoing("PLAY") & tick & head.valid),
            ready_rest.eq(take_rest | fsm.ongoing("DRAIN") | fsm.ongoing("DROP") |
                          waiting & head.valid & ~head.begin),
            starts.eq(due | start_rest),
            take.eq(due | take_rest),
            head.ready.eq(due | ready_rest),
        ]

        # `passed`: taken in a tick in Wait for a timed head, cleared in
        # Drop and Drain, so that nothing of the start's decision is in
        # front of it: a head that starts has its instant now, so 0 is
        # taken in the tick it starts.
        self.sync += If(fsm.ongoing("DROP") | fsm.ongoing("DRAIN"),
            passed.eq(0),
        ).Elif(fsm.ongoing("WAIT") & self.tick & head.valid & head.begin & ~head.at_once,
            passed.eq(behind),
        )

        # A set taken goes onto `source` for one clock, `plan` with a
        # packet's first; the events; `chain`.
        self.sync += [
            source.valid.eq(take),
            If(take,
                source.tx.eq(head.channels),
                source.i0.eq(head.i0), source.q0.eq(head.q0),
                source.i1.eq(head.i1), source.q1.eq(head.q1),
            ),
            self.plan.valid.eq(starts),
            If(starts, self.plan.sets.eq(head.sets), self.plan.has_sets.eq(head.sets != 0)),
            self.played.eq(ends),
            self.late.eq(late),
            If(~self.play,
                chain.eq(0),
            ).Elif(tick,
                chain.eq(ends),
            ),
        ]
