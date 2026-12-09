#
# iqstream.py: the IQ stream's top: its crossings and its joining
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
# The IQ stream's top: its six crossings, rows 28 to 33 (CDC-001, ARCH-031),
# the two stream crossings on the pair's reset levels that the data port gives
# (ARCH-084), the library's components between its modules, and the joining.
# The crossings are what join its modules of the two clocks (MOD-003), and a
# crossing is in a block's top module (ARCH-080).
# Its own logic is four gates and a register where signals are joined:
# the unpack's `clear` is the flush's `run` inverted, the flush's `tx_on`
# is "mode.tx is not 0", the latch's `has_sets` is "rx_sets is not 0", and
# iq_rx_packets' event is the sender's `kept` with its `samples`, taken a
# clock late as `kept` is.
# It hands its register block over as `register_blocks`, `{"iq": ...}`,
# and leaves it out of its own collection.

from migen import Cat, ClockDomainsRenamer, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.axi_reader import AXIReader
from bitqan.common.axi_writer import AXIWriter
from bitqan.common.bit_crossing import BitCrossing
from bitqan.common.event_counter import EventCounter
from bitqan.common.setting_latch import SettingLatch
from bitqan.common.stream_crossing import StreamCrossing
from bitqan.iqstream.check import Check
from bitqan.iqstream.cutter import Cutter
from bitqan.iqstream.flush import Flush
from bitqan.iqstream.layouts import IQ_RX_SETTINGS, rx_sample, tx_set
from bitqan.iqstream.packets import IQ_WORD_SIZE
from bitqan.iqstream.player import Player
from bitqan.iqstream.registers import Registers
from bitqan.iqstream.ring import Ring
from bitqan.iqstream.sender import Sender
from bitqan.iqstream.unpack import Unpack
from bitqan.rfic.layouts import mode, run, sample_rx, sample_tx
from bitqan.slots.layouts import slot_rx, slot_status, slot_status_rfic, slot_tx

# The crossings' depths: the sender holds crossing 28 for up to 9 clocks;
# crossing 29 takes a word in every clock of the port.
IQ_ROW_28_DEPTH = 16
IQ_ROW_29_DEPTH = 8

# The reader's bursts out at once.
IQ_READ_AHEAD = 4


class IQStream(LiteXModule):
    """The IQ stream: the radio's samples to and from packets on slot 1,
    every packet timed.

    Streams:  `sample_rx` (sample_rx, in, the port's clock): never waits;
              its `ready` the cutter's constant 1 (ARCH-008).
              `sample_tx` (sample_tx, out, the port's clock): registers;
              never waits.
              `tx` (slot_tx, out, sys): slot 1's payloads, whole, from the
              sender's payload queue.
              `rx` (slot_rx, in, sys): slot 1's payloads; `ready` is the
              constant 1.
    Records:  `mode` (mode, in, sys); `run` (run, in, the port's clock):
              between runs, the data port's register, for the player;
              `status` (slot_status, in, sys);
              `status_rfic` (slot_status_rfic, in, the port's clock):
              slot 1's `set` as the slots cross it, their register; the
              cutter takes it as it comes, the block crosses it nowhere
              (CDC-004, ARCH-030, ARCH-122).
    Registers: the block `iq`, in `register_blocks`.
    Clock domains: `sys`, and the port's clock, named by `cd_rfic`.

    axi:          the HP2 port's AXIInterface.
    ring_base, ring_size: the ring's place and size in bytes.
    sys_clk_freq: sys's frequency in Hz.
    slowest_clock_sys: a clock of the slowest port in clocks of sys, the
                  data port's figure, for the flush.
    cd_rfic:      the name of the port's clock domain, the data port's.
    resets:       the ResetLevels of sys and the port's clock, the data
                  port's (rows 26 and 42), which rows 28 and 29 take.
    """

    def __init__(self, axi, ring_base, ring_size, sys_clk_freq, slowest_clock_sys, cd_rfic,
                 resets):
        """Builds the block; the parameters are the class's."""
        self.sample_rx = stream.Endpoint(sample_rx)
        self.sample_tx = stream.Endpoint(sample_tx)
        self.tx = stream.Endpoint(slot_tx)
        self.rx = stream.Endpoint(slot_rx)
        self.mode = Record(mode)
        self.run = Record(run)
        self.status = Record(slot_status)
        self.status_rfic = Record(slot_status_rfic)

        # The register block, handed over and left out of the collection.
        self.registers = Registers(ring_base, ring_size)
        self.register_blocks = {"iq": self.registers}
        self.autocsr_exclude = {"registers"}

        # The modules: two in the port's clock, six in sys.
        self.cutter = ClockDomainsRenamer(cd_rfic)(Cutter())
        self.player = ClockDomainsRenamer(cd_rfic)(Player())
        self.sender = Sender(sys_clk_freq)
        self.check = Check()
        self.ring = Ring(ring_base, ring_size // IQ_WORD_SIZE)
        self.unpack = Unpack()
        self.flush = Flush(slowest_clock_sys)

        # The components between them: the two AXI masters, and the six
        # crossings.
        self.writer = AXIWriter(axi)
        self.reader = AXIReader(axi, IQ_READ_AHEAD)
        self.row_28 = StreamCrossing(rx_sample, cd_rfic, "sys", IQ_ROW_28_DEPTH, resets)
        self.row_29 = StreamCrossing(tx_set, "sys", cd_rfic, IQ_ROW_29_DEPTH, resets)
        self.row_30 = SettingLatch(IQ_RX_SETTINGS, "sys", cd_rfic)
        self.row_31 = BitCrossing("sys", cd_rfic)
        self.row_32 = BitCrossing(cd_rfic, "sys")
        self.row_33 = EventCounter(cd=cd_rfic, events=2)

        self._receive()
        self._transmit()
        self._counts()

    def _receive(self):
        """Receive: the port's words through the cutter, crossing 28 and
        the sender to the slot; the settings through row 30."""
        cutter, sender, regs, latch = self.cutter, self.sender, self.registers, self.row_30
        self.comb += [
            self.sample_rx.connect(cutter.sample),
            cutter.source.connect(self.row_28.sink),
            self.row_28.source.connect(sender.sink),
            sender.source.connect(self.tx),
            # The settings as written, committed by iq_apply, in force
            # between packets (REG-003).
            latch.i.channels.eq(regs.rx_channels.storage),
            latch.i.sets.eq(regs.rx_sets.storage),
            latch.i.has_sets.eq(regs.rx_sets.storage != 0),
            latch.i.duplex.eq(regs.duplex.storage),
            latch.commit.eq(regs.commit),
            latch.apply.eq(cutter.apply),
            cutter.setting.eq(latch.o),
            cutter.arrived.eq(latch.arrived),
            # Slot 1's set in the port's clock, the slots' copy: while it
            # is low the cutter begins nothing (ARCH-122).
            cutter.status_rfic.eq(self.status_rfic),
            # The sender's records and settings.
            sender.set.eq(self.status.set),
            sender.alive.eq(self.mode.alive),
            sender.time.eq(self.mode.time),
            sender.free_kb.eq(self.ring.space),
            sender.idle_ms.eq(regs.idle),
            self.check.announce.connect(sender.announce),
        ]

    def _transmit(self):
        """Transmit: the slot through the check, the ring and its masters,
        the unpack, crossing 29 and the player to the port; the flush and
        its handshake through rows 31 and 32."""
        check, ring, unpack, player, flush = (self.check, self.ring, self.unpack, self.player,
                                              self.flush)
        self.comb += [
            self.rx.connect(check.sink),
            check.tx.eq(self.mode.tx),
            check.source.connect(ring.sink),
            ring.write_cmd.connect(self.writer.cmd),
            ring.write_data.connect(self.writer.data),
            self.writer.done.connect(ring.write_done),
            ring.read_cmd.connect(self.reader.cmd),
            self.reader.data.connect(ring.read_data),
            ring.source.connect(unpack.sink),
            unpack.source.connect(self.row_29.sink),
            self.row_29.source.connect(player.sink),
            player.tick.eq(self.sample_rx.valid),
            player.now.eq(self.sample_rx.time),
            player.between.eq(self.run.between),
            player.source.connect(self.sample_tx),
            player.plan.connect(self.cutter.plan),
            # The flush: what stops it, what it runs.
            flush.enable.eq(self.registers.enable),
            flush.tx_on.eq(self.mode.tx != 0),
            flush.alive.eq(self.mode.alive),
            flush.ring_fault.eq(ring.fault),
            flush.ring_empty.eq(ring.empty),
            flush.check_idle.eq(check.idle),
            check.run.eq(flush.run),
            ring.run.eq(flush.run),
            unpack.clear.eq(~flush.run),
            self.row_31.i.eq(flush.play),
            player.play.eq(self.row_31.o),
            self.row_32.i.eq(player.live),
            flush.live.eq(self.row_32.o),
        ]

    def _counts(self):
        """The events into the register block; the player's two through
        row 33."""
        regs = self.registers

        # The sender's `kept` is a register, a clock after the payload's
        # last word left the queue's stage; `samples` stood with that word,
        # so it is taken a clock later too, before the next payload's first
        # word changes it.
        samples = Signal(reset_less=True)
        self.sync += samples.eq(self.sender.samples)
        self.comb += [
            self.row_33.event.eq(Cat(self.player.played, self.player.late)),
            regs.played_count.eq(self.row_33.count[0]),
            regs.late_count.eq(self.row_33.count[1]),
            regs.packets.eq(self.sender.kept & samples),
            regs.held.eq(self.sender.held),
            regs.refused.eq(self.sender.refused),
            regs.queue_dropped.eq(self.sender.dropped),
            regs.unknown.eq(self.check.unknown),
            regs.disabled.eq(self.check.disabled),
            regs.check_overflow.eq(self.check.overflow),
            regs.ring_overflow.eq(self.ring.overflow),
            regs.taken.eq(self.ring.taken),
            regs.latch.eq(self.flush.latch),
            regs.free_kb.eq(self.ring.space),
            regs.fault.eq(self.flush.fault),
        ]
