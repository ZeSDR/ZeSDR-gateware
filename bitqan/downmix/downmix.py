#
# downmix.py: Downmix, the downmixers' block: its modules and two crossings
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
# The block `dmx`: it makes its modules, joins them stream to stream, and holds
# the two crossings between its two halves, rows 37 and 38 of the system
# design's table (ARCH-080, MOD-003). It has no logic of its own: where the
# record of the settings in force is split (each downmixer's fields, the
# header's `settings` as its lowest 16 bits, the four codes for Start), the
# split is a selection of wires.
#
#   in the port's clock   Start, the two tables, the four downmixers, the
#                         framer (written in `sys` and renamed here)
#   row 37                SettingLatch: Settings' word into the port's
#                         clock, without a rank of its own; its commit
#                         is the clock the word loads (the commits are
#                         taken in sys, by a latch a downmixer), applied
#                         by Start
#   row 38                StreamCrossing of downmix.packet, 16 words, out
#                         of the port's clock, on the pair's reset levels
#                         that the data port gives (ARCH-084)
#   in sys                Settings, the Sender, Registers
#
# Nothing else crosses (CDC-001): the slot's `set` is read in sys by the
# sender, and in the port's clock by Start as `status_rfic`, the copy the
# slots cross once (row 45, theirs: CDC-004, ARCH-030, ARCH-122); whether
# receive is on comes with sample_rx; both counts are kept in sys.

from migen import Cat
from migen.genlib.record import Record
from litex.gen import ClockDomainsRenamer, LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.setting_latch import SettingLatch
from bitqan.common.stream_crossing import StreamCrossing
from bitqan.downmix import layouts, packets
from bitqan.downmix.downmixer import Downmixer
from bitqan.downmix.framer import Framer
from bitqan.downmix.registers import Registers
from bitqan.downmix.sender import Sender
from bitqan.downmix.settings import Settings
from bitqan.downmix.start import Start
from bitqan.downmix.table import Table
from bitqan.rfic.layouts import mode, sample_rx
from bitqan.slots.layouts import slot_status, slot_status_rfic, slot_tx

# Row 38's depth: a word in every clock of the port's, and the header's
# four clocks of hold behind the mend.
DMX_CROSSING_DEPTH = 16

# The downmixers a table serves.
DMX_PER_TABLE = 2


class Downmix(LiteXModule):
    """The downmixers' block.

    Streams:  `sample_rx`, layout rfic.sample_rx, in the port's clock,
              never waits: the radio's instants; its `ready` Start's
              constant 1 (ARCH-008). `tx`, layout slots.slot_tx, in sys: whole payloads
              for slot 2.
    Records:  `mode` (rfic.mode, in sys): of it only `alive` is read.
              `status` (slots.slot_status, in sys): slot 2's `set` and
              `max_payload`.
              `status_rfic` (slots.slot_status_rfic, in the port's
              clock): slot 2's `set`, the copy the slots cross once (row
              45), a register of theirs; Start runs nothing while it is
              low (ARCH-122).
    Registers: the block `dmx`, in `registers`, handed over as
              `register_blocks`.
    Clock domains: sys and the port's, crossed by rows 37 and 38.

    cd_rfic: the name of the port's clock domain.
    resets:  the ResetLevels of sys and the port's clock, the data port's
             (rows 26 and 42), which row 38 takes.
    """

    def __init__(self, cd_rfic, resets):
        """Builds and joins the modules and the two crossings; `cd_rfic`
        and `resets` are the class's."""
        self.sample_rx = stream.Endpoint(sample_rx)
        self.tx = stream.Endpoint(slot_tx)
        self.mode = Record(mode)
        self.status = Record(slot_status)
        self.status_rfic = Record(slot_status_rfic)

        # The modules of sys, the registers handed over by name and left
        # out of the block's own collection.
        self.registers = registers = Registers()
        self.settings = settings = Settings()
        self.sender = sender = Sender()
        self.register_blocks = {"dmx": registers}
        self.autocsr_exclude = {"registers"}

        # The modules of the port's clock, written in sys and renamed.
        in_port = ClockDomainsRenamer({"sys": cd_rfic})
        self.start = start = in_port(Start())
        tables = [in_port(Table()) for _ in range(packets.DOWNMIXERS // DMX_PER_TABLE)]
        mixers = [in_port(Downmixer()) for _ in range(packets.DOWNMIXERS)]
        self.framer = framer = in_port(Framer())
        for n, table in enumerate(tables):
            setattr(self, f"table{n}", table)
        for n, mixer in enumerate(mixers):
            setattr(self, f"downmixer{n}", mixer)

        # The two crossings (ARCH-080): row 37 and row 38.
        self.latch = latch = SettingLatch([(name, bits, 0) for name, bits in layouts.setting],
                                          "sys", cd_rfic, with_commit=False, with_pending=True)
        self.crossing = crossing = StreamCrossing(layouts.packet, cd_rfic, "sys",
                                                  DMX_CROSSING_DEPTH, resets)

        # The registers to the settings, downmixer by downmixer; the
        # settings' word to row 37.
        for n, (mixer, inputs) in enumerate(zip(registers.mixers, settings.inputs, strict=True)):
            self.comb += [
                inputs.decimation.eq(mixer.decimation.storage),
                inputs.frequency.eq(mixer.frequency.storage),
                inputs.channel.eq(mixer.channel.storage),
                inputs.apply.eq(registers.apply[n]),
            ]
        self.comb += [
            settings.max_payload.eq(self.status.max_payload),
            registers.frames.eq(settings.word.frames),
            latch.i.raw_bits().eq(settings.word.raw_bits()),
            latch.commit.eq(settings.loaded),
        ]

        # The port's instants and slot 2's crossed `set` to Start; Start and
        # the latch.
        in_force = latch.o
        self.comb += [
            self.sample_rx.connect(start.sink),
            start.codes.eq(Cat(*[layouts.mixer_field(in_force, "code", n)
                                 for n in range(packets.DOWNMIXERS)])),
            start.frames.eq(in_force.frames),
            start.pending.eq(latch.pending),
            start.idle.eq(framer.idle),
            start.status_rfic.eq(self.status_rfic),
            latch.apply.eq(start.apply),
        ]

        # The instants to every downmixer, each with its settings in force
        # and its port of a table.
        for n, mixer in enumerate(mixers):
            port = getattr(tables[n // DMX_PER_TABLE], "ab"[n % DMX_PER_TABLE])
            self.comb += [
                start.source.connect(mixer.sink, omit={"ready"}),
                mixer.code.eq(layouts.mixer_field(in_force, "code", n)),
                mixer.channel.eq(layouts.mixer_field(in_force, "channel", n)),
                mixer.k.eq(layouts.mixer_field(in_force, "k", n)),
                mixer.phase.connect(port.sink),
                port.source.connect(mixer.wave),
                mixer.source.connect(framer.sinks[n]),
            ]

        # The framer, with the settings in force and Start's framing.
        self.comb += [
            framer.frames.eq(in_force.frames),
            framer.samples.eq(in_force.samples),
            framer.settings.eq(in_force.raw_bits()[:layouts.DMX_SETTINGS_BITS]),
            framer.framing.raw_bits().eq(start.framing.raw_bits()),
        ]

        # The packets across row 38 to the sender, and on to the slot.
        self.comb += [
            framer.source.connect(crossing.sink),
            crossing.source.connect(sender.sink),
            sender.set.eq(self.status.set),
            sender.alive.eq(self.mode.alive),
            sender.source.connect(self.tx),
            registers.kept.eq(sender.kept),
            registers.gate_dropped.eq(sender.gate_dropped),
            registers.queue_dropped.eq(sender.queue_dropped),
        ]
