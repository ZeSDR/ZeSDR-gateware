#
# settings.py: Settings, the downmixers' committed settings as one word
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
# The downmixers' Settings: of the registers' values one consistent word for
# the port's clock. Each downmixer's three registers are committed together by
# its own SettingLatch at its bit of dmx_apply (REG-003, ARCH-077, ARCH-056,
# REQ-DMX-004); in one domain, without `apply`, so that the latch's `o` is the
# committed set itself. Each decimation register gives its code here, once, in
# front of its latch, which commits the code (REG-001): so the committed code
# is a register. With the codes and the slot's max_payload the frames a packet
# holds are divided anew whenever the word is stale, after a commit or a change
# of the room; the word then takes the four committed sets with the frames and
# the samples they make, all 80 bits in one clock (REQ-DMX-001). The division
# is one state here, not a module of its own: it has this one user.
#
#   REST    the word is not stale, or the division was abandoned; a
#           division begins from here when the word is stale and no commit
#           is in this clock
#   DIVIDE  12 clocks, the quotient's highest bit first; a commit or a
#           change of the room sends it back to REST
#   LOAD    the word takes the sets, `frames` and `samples`

from types import SimpleNamespace

from migen import Case, Cat, If, Mux, Signal
from migen.genlib.fsm import FSM, NextState, NextValue
from migen.genlib.record import Record
from litex.gen import LiteXModule

from bitqan.common.setting_latch import SettingLatch
from bitqan.downmix import layouts, model, packets
from bitqan.downmix.mixerregisters import DMX_CHANNEL_BITS, DMX_DECIMATION_BITS, DMX_FREQUENCY_BITS
from bitqan.net.frame import NET_LENGTH_BITS

# A downmixer's committed set: its decimation's code and its other two
# registers, with their reset values, every downmixer off.
DMX_MIXER_SETTINGS = [
    ("code", model.CODE_BITS, 0),
    ("frequency", DMX_FREQUENCY_BITS, 0),
    ("channel", DMX_CHANNEL_BITS, 0),
]

# The divisor: the samples of a frame, at most 32; the remainder one bit
# wider, as it is shifted before it is compared.
DMX_DIVISOR_BITS = packets.FRAME_INSTANTS.bit_length()
DMX_REMAINDER_BITS = DMX_DIVISOR_BITS + 1


class Settings(LiteXModule):
    """The downmixers' committed settings with the frames they make.

    Signals, all in sys:
      inputs[n] (in): downmixer n's `decimation`, `frequency` and
              `channel`, the storages of Registers, and `apply`, the
              commit of its latch, a register of Registers.
      max_payload (in, 16 bits): slot 2's status.max_payload; a register
              of the slots.
      word (out): a record of layout downmix.setting, for row 37;
              registers.
      loaded (out): high in the clock in which `word` takes a value
              that differs from the one it holds: the commit that row 37's
              SettingLatch marks for its `pending`.
    Registers: none (they are Registers').
    Clock domains: sys.
    """

    def __init__(self):
        """Builds the four latches, the room, the division and the word."""
        count = packets.DOWNMIXERS
        self.max_payload = Signal(NET_LENGTH_BITS)
        self.word = Record(layouts.setting)
        self.loaded = Signal()

        # A latch a downmixer, committed by its bit of dmx_apply; its
        # inputs handed on as one value per downmixer. The latch takes the
        # decimation's code: 4, 8, 16, 32 give 2 to 5, any other value 0,
        # off (REQ-DMX-002); derived in front of the latch, so that the
        # committed code is a register and no derivation stands in the
        # comparison of the sets below (ARCH-062).
        latches, self.inputs = [], []
        for n in range(count):
            latch = SettingLatch(DMX_MIXER_SETTINGS, "sys", "sys", with_apply=False)
            setattr(self.submodules, f"latch{n}", latch)
            decimation = Signal(DMX_DECIMATION_BITS, name=f"decimation{n}")
            frequency = Signal(DMX_FREQUENCY_BITS, name=f"frequency{n}")
            channel = Signal(DMX_CHANNEL_BITS, name=f"channel{n}")
            self.comb += [
                Case(decimation, {
                    **{d: latch.i.code.eq(model.code(d)) for d in model.DECIMATIONS},
                    "default": latch.i.code.eq(0),
                }),
                latch.i.frequency.eq(frequency),
                latch.i.channel.eq(channel),
            ]
            self.inputs.append(SimpleNamespace(decimation=decimation, frequency=frequency,
                                               channel=channel, apply=latch.commit))
            latches.append(latch)
        codes = [latch.o.code for latch in latches]

        # The room: the samples a payload has room for behind its header, 0
        # while max_payload is the header or less. It fits 12 bits: the
        # SDR's largest packet is NET_SDR_PACKET_MAX.
        room = Signal(layouts.DMX_COUNT_BITS)
        room_made = Signal(layouts.DMX_COUNT_BITS)
        behind = Signal(NET_LENGTH_BITS)
        self.comb += behind.eq(self.max_payload - packets.HEADER_SIZE)
        self.sync += room.eq(Mux(self.max_payload > packets.HEADER_SIZE,
                                 behind[(packets.SAMPLE_SIZE - 1).bit_length():], 0))

        # A commit in this clock: any latch's.
        committing = Signal()
        self.comb += committing.eq(Cat(*[latch.commit for latch in latches]) != 0)

        # The sets as the word holds them, and whether they differ, which
        # only `loaded` asks. The word is stale after a commit, until it
        # is loaded, or while the room is not the one it was made for: a
        # register, `committed`, set by a commit, kept through a load in
        # the same clock, cleared by the load, so that the comparison of
        # the sets is not in the state's path (ARCH-062). A commit that
        # changes no set makes the word anew: the same word, and `loaded`
        # stays low.
        sets = Cat(*[Cat(codes[n], latches[n].o.channel) for n in range(count)],
                   *[latch.o.frequency for latch in latches])
        held = self.word.raw_bits()[:len(sets)]
        changed = Signal()
        committed = Signal()
        stale = Signal()
        self.comb += [changed.eq(sets != held), stale.eq(committed | (room != room_made))]

        # The divisor: the samples of a frame, 32 >> c for each code that
        # is not 0.
        per_frame = Signal(DMX_DIVISOR_BITS)
        self.comb += per_frame.eq(sum(Mux(code != 0, packets.FRAME_INSTANTS >> code, 0)
                                      for code in codes))

        # The division's registers: the dividend shifted out at the top, the
        # quotient shifted in at the bottom.
        dividend = Signal(layouts.DMX_COUNT_BITS)
        quotient = Signal(layouts.DMX_COUNT_BITS)
        divisor = Signal(DMX_DIVISOR_BITS)
        remainder = Signal(DMX_REMAINDER_BITS)
        bits = Signal(max=layouts.DMX_COUNT_BITS + 1)
        shifted = Signal(DMX_REMAINDER_BITS)
        fits = Signal()
        self.comb += [
            shifted.eq(Cat(dividend[-1], remainder)),
            fits.eq(shifted >= divisor),
        ]

        # The state machine. Whether the sets differ from the word's is kept
        # from the division's start: a commit would send it back to REST, so
        # the sets stand until LOAD.
        sets_changed = Signal()
        self.fsm = fsm = FSM(reset_state="REST")
        fsm.act("REST",
            # Not in a commit's clock: the latch's set changes in the next,
            # and a division begun now would load a set it was not made for.
            If(stale & ~committing,
                NextValue(sets_changed, changed),
                NextValue(room_made, room),
                NextValue(dividend, room),
                NextValue(divisor, per_frame),
                NextValue(quotient, 0),
                NextValue(remainder, 0),
                NextValue(bits, layouts.DMX_COUNT_BITS),
                NextState("DIVIDE"),
            ),
        )
        fsm.act("DIVIDE",
            If(committing | (room != room_made),
                NextState("REST"),
            ).Else(
                NextValue(dividend, dividend << 1),
                NextValue(quotient, Cat(fits, quotient)),
                NextValue(remainder, Mux(fits, shifted - divisor, shifted)),
                NextValue(bits, bits - 1),
                If(bits == 1, NextState("LOAD")),
            ),
        )
        fsm.act("LOAD",
            NextState("REST"),
        )

        # `committed`: set by a commit, also by one in LOAD's clock, which
        # loads the sets before it; cleared by LOAD.
        self.sync += committed.eq(committing | (committed & ~fsm.ongoing("LOAD")))

        # The word: the sets with the frames and the samples they make, all in
        # one clock; a divisor of 0 gives 0 and 0. `loaded` where the sets or
        # the counts differ from the word's: a room that gives the same counts
        # loads the same word, which no apply needs. The samples, `room_made`
        # less the remainder, differ from the word's where the remainder
        # differs from `room_made` less the word's samples, `beside`: a
        # register, made in DIVIDE, in which neither changes, so that no
        # subtraction stands in front of the comparison (ARCH-062).
        none = Signal()
        frames = Signal(layouts.DMX_COUNT_BITS)
        samples = Signal(layouts.DMX_COUNT_BITS)
        beside = Signal(layouts.DMX_COUNT_BITS, reset_less=True)
        samples_differ = Signal()
        self.sync += beside.eq(room_made - self.word.samples)
        self.comb += [
            none.eq(divisor == 0),
            frames.eq(Mux(none, 0, quotient)),
            samples.eq(Mux(none, 0, room_made - remainder)),
            samples_differ.eq(Mux(none, self.word.samples != 0, remainder != beside)),
            self.loaded.eq(fsm.ongoing("LOAD") & (sets_changed | (frames != self.word.frames)
                                                  | samples_differ)),
        ]
        self.sync += If(fsm.ongoing("LOAD"),
            self.word.raw_bits().eq(Cat(sets, frames, samples)),
        )
