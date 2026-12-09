#
# linux_mac.py: LinuxMac, Linux's MAC and DMA joined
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
# Linux's MAC's LinuxMac: the block's modules, its four bus masters and its
# interfaces, joined. It holds no logic of its own: each DMA half has its own
# reader and writer on its own HP port, so nothing is shared between them
# (REQ-NET-007). Its one register block, `gem`, is GemRegisters, which stays
# its submodule and is handed to bitqan/system through `register_blocks`
# (ARCH-080), left out of LinuxMac's own collection of registers.

from litex.gen import LiteXModule

from bitqan.common.axi_reader import AXIReader
from bitqan.common.axi_writer import AXIWriter
from bitqan.gem.registers import GemRegisters
from bitqan.gem.rx_dma import RxDma
from bitqan.gem.rx_join import RxJoin
from bitqan.gem.rx_store import RxStore
from bitqan.gem.segment import Segment
from bitqan.gem.tx_dma import TxDma

# The readers' bursts ahead: each half takes a run's words before it
# commands the next. A microsecond in Hz, for Coalesce's clocks.
LINUX_MAC_AHEAD = 1
LINUX_MAC_MICROSECOND_HZ = 1_000_000


class LinuxMac(LiteXModule):
    """The network card that Linux's macb driver sees.

    axi_rx:       the PS's HP0, a litex AXIInterface of 32 bits clocked
                  by sys: the receive half's reader and writer.
    axi_tx:       the PS's HP1, the same: the transmit half's.
    sys_clk_freq: sys's frequency in Hz, the library's SYS_CLK_FREQ; Coalesce
                  counts its microseconds in it.

    Streams, all in sys:
      linux_rx     sink, net.frame, arriving, never waits: from the shared
                   path; `ready` is the constant 1.
      linux_local  sink, net.frame, whole: a slot's frames for Linux.
      linux_tx     source, net.frame, arriving, may wait: to the shared
                   path; `fill` with the last word.
    Records and signals:
      station      out, net.station: what the driver asked to receive.
      irq          out, a register: the level to the PS's IRQ_F2P.
    Registers: the block `gem` (GemRegisters), in `register_blocks`.
    Clock domain: sys alone; no crossing, no upstream core.
    """

    def __init__(self, axi_rx, axi_tx, sys_clk_freq):
        """Builds the block; the parameters are the class's."""
        # The register block, out of this module's own collection.
        self.registers = registers = GemRegisters(sys_clk_freq // LINUX_MAC_MICROSECOND_HZ)
        self.autocsr_exclude = {"registers"}
        self.register_blocks = {"gem": registers}
        self.station = registers.station
        self.irq = registers.irq

        # Receive: the store, the join, the DMA on HP0.
        self.rx_store = store = RxStore()
        self.rx_join = join = RxJoin()
        self.rx_dma = rx = RxDma()
        self.rx_reader = rx_reader = AXIReader(axi_rx, LINUX_MAC_AHEAD)
        self.rx_writer = rx_writer = AXIWriter(axi_rx)
        self.linux_rx = store.sink
        self.linux_local = join.local
        self.comb += [
            store.source.connect(join.store),
            join.source.connect(rx.sink),
        ]

        # Transmit: the DMA on HP1, then Segment.
        self.tx_dma = tx = TxDma()
        self.segment = segment = Segment()
        self.tx_reader = tx_reader = AXIReader(axi_tx, LINUX_MAC_AHEAD)
        self.tx_writer = tx_writer = AXIWriter(axi_tx)
        self.linux_tx = segment.source
        self.comb += [
            tx.job.connect(segment.job),
            tx.runs.connect(segment.runs),
        ]

        # Each half's four memory streams to its own port's masters.
        for dma, reader, writer in ((rx, rx_reader, rx_writer), (tx, tx_reader, tx_writer)):
            self.comb += [
                dma.read_cmd.connect(reader.cmd),
                reader.data.connect(dma.read_data),
                dma.write_cmd.connect(writer.cmd),
                dma.write_data.connect(writer.data),
                writer.done.connect(dma.write_done),
            ]

        # The records between GemRegisters and the others, and the events.
        self.comb += [
            store.enable.eq(registers.rx_control.enable),
            rx.control.eq(registers.rx_control),
            registers.rx_status.eq(rx.status),
            tx.control.eq(registers.tx_control),
            registers.tx_status.eq(tx.status),
            registers.store_overrun.eq(store.overrun),
            registers.store_disabled.eq(store.disabled),
            registers.join_late.eq(join.late),
            registers.segmented.eq(segment.segmented),
            registers.segments.eq(segment.segments),
            registers.segment_dropped.eq(segment.dropped),
        ]
