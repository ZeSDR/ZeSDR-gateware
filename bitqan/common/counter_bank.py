#
# counter_bank.py: many counts of one block in one memory, with one adder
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
# The library's CounterBank: the counts of a block with eight or more of them
# in sys (ARCH-074, RES-001), a word of memory each and one 32-bit adder for
# all. The counts wrap at 2^32.
#
# The pipeline, in clocks of sys:
#   c-1   an input's event arrives: registered in its input's hold, and,
#         when the turn comes to that input next, in the take as well:
#         the take's registers get, a clock ahead, what the hold under
#         the next turn will hold
#   c     the turn is at that input: the take's registers hold its event,
#         the count's word is read (the memory's output register), the
#         bypass and the fresh bit looked at, from the take's registers
#         and not through the choice among the holds (ARCH-062)
#   c+1   the word, or the bypass, or 0 if fresh, plus the amount, is
#         written back: one carry chain from the memory's output register
#         into its write port
#
# Software reads a count through a read port of its own: the word in the
# clock after its address, masked by the count's fresh bit.
#
# How the bank meets the register bus: `bus` is LiteX's CSR bus as it is seen
# within the block's place (word addresses 0 to 511 of the place, `re` high
# only for a read of this place). The top level makes that view (it owns the
# places, ARCH-080) and ORs the bank's `dat_r` into the bus's, beside LiteX's
# own bank of the block, which reads 0 at the counts' places. LiteX's own
# collection does not see the counts: the export takes them from `registers`.

from migen import Array, Case, If, Memory, Module, Mux, Signal, log2_int

from litex.soc.interconnect import csr_bus, stream

from bitqan.common import module_tree
from bitqan.common.queue import set_memory_kind

# The bank's limits.
COUNTER_BANK_COUNTS_MAX = 256       # Counts in one bank.
COUNTER_BANK_INPUTS_MAX = 8         # Event inputs of one bank.

# The most counts kept in LUT RAM; a bank with more is in block RAM. The
# kind is set, not left to Vivado.
COUNTER_BANK_LUT_COUNTS_MAX = 64

# A count's width: 32 bits, wrapping, one bus word.
COUNTER_BANK_COUNT_BITS = 32

# The words of one register block's place: LiteX's paging of 0x800 bytes.
COUNTER_BANK_PLACE_WORDS = 512


def event_description(counts, amount_bits):
    """The layout of one event input: `index`, the count it moves, and
    `amount`, what it adds.

    counts:      the number of counts of the bank.
    amount_bits: the width of `amount`: 1 for an input that counts events.
    Returns the stream.EndpointDescription. A stream that never waits
    (ARCH-008): its sink holds `ready` at 1.
    """
    return stream.EndpointDescription([("index", max(1, log2_int(counts, need_pow2=False))),
                                       ("amount", amount_bits)])


def bit(vector, index):
    """The bit of `vector` (a Signal) that `index` (a Signal) selects."""
    return Array(vector[n] for n in range(len(vector)))[index]


class CounterBank(Module):
    """Many counts of one block in sys, kept in one memory with one adder.

    Parameters:
      names:   the counts, in the order of their words in the memory: each
               a tuple (register name, description, place in the block in
               bus words). At most 256; the places need not follow each
               other.
      inputs:  the event inputs: each a tuple (name, width of `amount`),
               each name once. At most 8.
      spacing: the fewest clocks between two events of one input; at least
               the number of inputs, checked here. An event closer than
               that to the one before of its input may be lost; the bank
               keeps no flag of it.
      groups:  the sets of counts cleared together: each a tuple (name,
               list of count numbers). Bit g of `clear` is group g.

    Streams and signals, all in sys:
      events    the event inputs by their names in `inputs`: each a sink,
                layout event_description(), one event, `amount` added to
                count `index`. Never waits: `ready` is the constant 1
                (ARCH-008). Comes from registers.
      clear     in, a bit per group: high for a clock, the group's counts
                read 0 from the next clock on.
      bus       LiteX's CSR bus (csr_bus.Interface, 32 bits) as seen within
                the block's place: `adr` the word in the place, `re` a read
                of the place. A read of a count's place gives the count in
                `dat_r` in the next clock, 0 elsewhere; writes are ignored.

    Registers: none of LiteX's. `registers` lists, for the export, each
    count as a read-only register of one word: (name, description, place).
    """

    def __init__(self, names, inputs, spacing, groups=()):
        """Builds the bank; the parameters are the class's. Raises
        ValueError for a bank beyond its limits."""
        # The bank's limits, checked at elaboration.
        if not 1 <= len(names) <= COUNTER_BANK_COUNTS_MAX:
            raise ValueError(f"a bank holds 1 to {COUNTER_BANK_COUNTS_MAX} counts")
        if not 1 <= len(inputs) <= COUNTER_BANK_INPUTS_MAX:
            raise ValueError(f"a bank has 1 to {COUNTER_BANK_INPUTS_MAX} inputs")
        if len({name for name, _ in inputs}) != len(inputs):
            raise ValueError("every input needs a name of its own")
        if spacing < len(inputs):
            raise ValueError(f"spacing {spacing} is below the {len(inputs)} inputs")
        places = [place for _, _, place in names]
        if len(set(places)) != len(places) or not all(0 <= p < COUNTER_BANK_PLACE_WORDS
                                                      for p in places):
            raise ValueError("every count needs a place of its own within the block's place")
        self.registers = list(names)
        count = len(names)

        # The ports.
        self.clear = Signal(max(1, len(groups)))
        self.bus = csr_bus.Interface(data_width=COUNTER_BANK_COUNT_BITS,
                                     address_width=log2_int(COUNTER_BANK_PLACE_WORDS))
        events = []
        for name, amount_bits in inputs:
            event = stream.Endpoint(event_description(count, amount_bits), name=f"event_{name}")
            self.comb += event.ready.eq(1)
            events.append(event)
        self.events = {name: event for (name, _), event in zip(inputs, events, strict=True)}

        # The counts' memory: one write port, a read port for the events'
        # sums and one for software (LUT RAM up to 64 counts). A count's
        # fresh bit says it reads 0, whatever its word holds; reset sets
        # them all, so the memory needs no initial contents.
        self.memory = Memory(COUNTER_BANK_COUNT_BITS, count)
        self.specials += self.memory
        set_memory_kind(self.memory, "lut" if count <= COUNTER_BANK_LUT_COUNTS_MAX else "block")
        self.fresh = Signal(count, reset=2**count - 1)
        self._add(self._hold_and_turn(events), count, groups)
        self._read()

    def _hold_and_turn(self, events):
        """Holds each input's event in a register until its turn comes;
        the turn moves to the next input in every clock, so one event is
        taken a clock, the inputs in turn. Returns the held event under
        the turn, the take, as a dict of `valid`, `index` and `amount`:
        registers, loaded a clock ahead with what the hold under the next
        turn will hold."""
        index_bits = len(events[0].index)
        amount_bits = max(len(event.amount) for event in events)
        valid = [Signal() for _ in events]
        index = [Signal(index_bits, reset_less=True) for _ in events]
        amount = [Signal(amount_bits, reset_less=True) for _ in events]
        turn = Signal(max=max(2, len(events)))
        following = Signal.like(turn)

        # The turn: 0, 1, ..., inputs - 1, 0, ...; `following` is the
        # turn of the next clock.
        self.comb += If(turn == len(events) - 1, following.eq(0)).Else(following.eq(turn + 1))
        self.sync += turn.eq(following)

        # Each input's hold: set by an event, emptied when its turn takes
        # it. An event that finds it full and not taken replaces the one it
        # holds: the spacing keeps that from happening. `upcoming` is what
        # the hold holds in the next clock.
        upcoming = []
        for k, event in enumerate(events):
            hold = dict(valid=Signal(), index=Signal(index_bits),
                        amount=Signal(amount_bits))
            self.comb += [
                hold["valid"].eq(event.valid | (valid[k] & (turn != k))),
                hold["index"].eq(Mux(event.valid, event.index, index[k])),
                hold["amount"].eq(Mux(event.valid, event.amount, amount[k])),
            ]
            self.sync += [valid[k].eq(hold["valid"]), index[k].eq(hold["index"]),
                          amount[k].eq(hold["amount"])]
            upcoming.append(hold)

        # The take: the hold under the next turn as it will stand, into
        # registers, so that the read, the bypass and the fresh bit start
        # from registers and not from the choice among the holds
        # (ARCH-062).
        take = dict(valid=Signal(), index=Signal(index_bits, reset_less=True),
                    amount=Signal(amount_bits, reset_less=True))
        self.sync += [take[name].eq(Array(hold[name] for hold in upcoming)[following])
                      for name in take]
        return take

    def _follows(self, write, index):
        """Whether the event taken now, on count `index`, follows one of
        the same count whose sum `write` (the memory's write port) is
        writing in this clock: its word is then the bypass, not the
        memory's."""
        return write.we & (write.adr == index)

    def _add(self, take, count, groups):
        """Reads the word of the count taken (`take`, the held event under
        the turn), adds its amount in the next clock and writes the sum
        back."""
        read = self.memory.get_port(async_read=False, has_re=True)
        write = self.memory.get_port(write_capable=True, read_capable=False)
        self.specials += read, write

        # The groups' clear as a mask of counts. It wins over the write of
        # an event taken before it; a write clears its count's fresh bit.
        clearing = Signal(count)
        for group, (_, members) in enumerate(groups):
            for member in members:
                self.comb += If(self.clear[group], clearing[member].eq(1))
        written = Signal(count)
        self.comb += If(write.we, written.eq(1 << write.adr))
        self.sync += self.fresh.eq((self.fresh & ~written) | clearing)

        # Clock c: the taken event's word is read. It starts from 0 if its
        # group is cleared in this clock, or if its count is fresh and no
        # event of the same count is being written now.
        add_valid = Signal()
        add_index = Signal(len(write.adr), reset_less=True)
        add_amount = Signal(len(take["amount"]), reset_less=True)
        add_zero = Signal(reset_less=True)
        add_bypass = Signal(reset_less=True)
        bypass_word = Signal(COUNTER_BANK_COUNT_BITS, reset_less=True)
        follows = self._follows(write, take["index"])
        self.comb += [read.adr.eq(take["index"]), read.re.eq(take["valid"])]
        self.sync += [
            add_valid.eq(take["valid"]),
            add_index.eq(take["index"]),
            add_amount.eq(take["amount"]),
            add_zero.eq(bit(clearing, take["index"]) |
                        (bit(self.fresh, take["index"]) & ~follows)),
            add_bypass.eq(follows),
            bypass_word.eq(write.dat_w),
        ]

        # Clock c+1: the sum, wrapping at 2^32, into the write port: one
        # carry chain from the memory's output register.
        word = Mux(add_zero, 0, Mux(add_bypass, bypass_word, read.dat_r))
        self.comb += [
            write.we.eq(add_valid),
            write.adr.eq(add_index),
            write.dat_w.eq(word + add_amount),
        ]

    def _read(self):
        """Software's read: the word of the count whose place `bus.adr`
        names, in the next clock; 0 while the count is fresh, and for a
        place that is no count's."""
        port = self.memory.get_port(async_read=False, has_re=True)
        self.specials += port

        # Clock A: the place to the count's number, the word read, and
        # whether it is shown.
        index = Signal(len(port.adr))
        hit = Signal()
        self.comb += Case(self.bus.adr, {place: [index.eq(number), hit.eq(1)]
                                         for number, (_, _, place) in enumerate(self.registers)})
        shown = Signal()
        self.comb += [port.adr.eq(index), port.re.eq(self.bus.re & hit)]
        self.sync += shown.eq(self.bus.re & hit & ~bit(self.fresh, index))

        # Clock A+1: the word, or 0.
        self.comb += If(shown, self.bus.dat_r.eq(port.dat_r))


def counter_banks(module):
    """Every CounterBank of a register block's module: itself or below it;
    none for anything that is no module (a region without one, None)."""
    if not isinstance(module, Module):
        return []
    found = [module] if isinstance(module, CounterBank) else []
    for _, child in module_tree.children(module):
        found += counter_banks(child)
    return found
