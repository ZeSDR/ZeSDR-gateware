#
# registers.py: GemRegisters, the register block gem the macb driver sees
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
# Linux's MAC's GemRegisters: every register Linux's macb driver reads or
# writes, at GEM's offsets, one bus word each at its place n, the offset
# divided by four (ARCH-051); the interrupt; the block's eight counts; the
# record `station`. The status, mask and clear registers are GEM's.
#
# Everything a write does ends in a register of this module: a kept bit, a
# status bit's clear, a mask bit, a command's pulse. No strobe leaves it
# but as a registered pulse of a control record (REG-002). A status bit
# is set in the clock after its event's pulse and cleared by a written 1;
# an event in the clock of the clearing write wins.
#
# The counts are one CounterBank (ARCH-074), whose read port the top
# level joins to the block's place beside LiteX's bank of this module; the
# places of the counts, and every other place below 0x400 the driver's
# contract does not name, are the library's CSRGap.

from functools import reduce
from operator import or_

from migen import Cat, If, Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRField, CSRStatus, CSRStorage

from bitqan.common.counter_bank import CounterBank
from bitqan.common.raw_csr import RawCSR
from bitqan.common.reserved import CSRGap
from bitqan.gem import layouts as gem
from bitqan.gem.coalesce import COALESCE_TIME_BITS, Coalesce
from bitqan.net import frame as net

# The block's places, in bus words: GEM's offsets divided by four.
GEM_NCR, GEM_NCFGR, GEM_NSR, GEM_DMACFG = 0x000 // 4, 0x004 // 4, 0x008 // 4, 0x010 // 4
GEM_TSR, GEM_RBQP, GEM_TBQP, GEM_RSR = 0x014 // 4, 0x018 // 4, 0x01c // 4, 0x020 // 4
GEM_ISR, GEM_IER, GEM_IDR, GEM_IMR = 0x024 // 4, 0x028 // 4, 0x02c // 4, 0x030 // 4
GEM_MAN, GEM_HRB, GEM_HRT = 0x034 // 4, 0x080 // 4, 0x084 // 4
GEM_SA1B, GEM_SA1T, GEM_MID = 0x088 // 4, 0x08c // 4, 0x0fc // 4
GEM_DCFG1, GEM_DCFG2, GEM_DCFG6 = 0x280 // 4, 0x284 // 4, 0x294 // 4
GEM_TX_IRQ_SHORT, GEM_TX_IRQ_LONG = 0x300 // 4, 0x304 // 4
GEM_COUNTS = 0x320 // 4             # The first count's place.
GEM_PLACES = 0x400 // 4             # The places of the block below 0x400.

# The constants the driver decides by (the driver's contract): MDIO's
# line high and the management port idle; a management frame of all ones;
# identification 2, revision 0x0100; no PCS, no user I/O, the status
# cleared by writing, a 32-bit bus; packet buffers; one queue, 32-bit
# addresses, segmentation offload.
GEM_NSR_VALUE = 0x0000_0006
GEM_MAN_VALUE = 0x0000_ffff
GEM_MID_VALUE = 0x0002_0100
GEM_DCFG1_VALUE = 0x0200_0001
GEM_DCFG2_VALUE = 0x0030_0000
GEM_DCFG6_VALUE = 0x0800_0000

# The two times' reset values, in microseconds.
GEM_TX_IRQ_SHORT_RESET = 100
GEM_TX_IRQ_LONG_RESET = 1000

# NCR's bits: four kept from bit 1 (local loopback, receive enable,
# transmit enable, management port enable); start and halt act.
GEM_NCR_KEPT, GEM_NCR_KEPT_BITS = 1, 4
GEM_NCR_RX_ENABLE, GEM_NCR_TX_ENABLE = 2, 3
GEM_NCR_START, GEM_NCR_HALT = 9, 10

# NCFGR's bits used: what else Linux receives; the receive buffer offset;
# receive checksum offload.
GEM_NCFGR_COPY_ALL, GEM_NCFGR_NO_BROADCAST = 4, 5
GEM_NCFGR_MULTICAST_HASH, GEM_NCFGR_UNICAST_HASH = 6, 7
GEM_NCFGR_OFFSET = 14
GEM_NCFGR_RX_CHECKSUM = 24

# DMACFG's bits used: transmit checksum offload; the receive buffer size
# in units of 64 bytes.
GEM_DMACFG_TX_CHECKSUM = 11
GEM_DMACFG_SIZE, GEM_DMACFG_SIZE_BITS = 16, 8
GEM_DMACFG_UNIT_SHIFT = 6

# TSR's and RSR's bits.
GEM_TSR_USED, GEM_TSR_GO, GEM_TSR_COMPLETE = 0, 3, 5
GEM_RSR_NOT_AVAILABLE, GEM_RSR_RECEIVED, GEM_RSR_OVERRUN = 0, 1, 2

# ISR's, IER's, IDR's and IMR's bits; four are set only while unmasked,
# and four raise irq at once, the other two when Coalesce says so.
GEM_ISR_RX_COMPLETE, GEM_ISR_RX_USED, GEM_ISR_TX_USED = 1, 2, 3
GEM_ISR_TX_COMPLETE, GEM_ISR_RX_OVERRUN, GEM_ISR_BUS_ERROR = 7, 10, 11
GEM_ISR_SET_WHILE_MASKED = (GEM_ISR_TX_USED, GEM_ISR_BUS_ERROR)
GEM_ISR_AT_ONCE = (GEM_ISR_RX_COMPLETE, GEM_ISR_RX_USED, GEM_ISR_RX_OVERRUN, GEM_ISR_BUS_ERROR)
GEM_ISR_COALESCED = (GEM_ISR_TX_USED, GEM_ISR_TX_COMPLETE)

# A ring's start: bits 31 to 2 of RBQP's and TBQP's word.
GEM_RING_SHIFT = 2

# The eight counts, in their order from place 200; the bank's inputs, one a
# module and two for Segment, are named where they are wired (_counts). Two
# events of one input are at least 8 clocks apart.
GEM_COUNTS_TABLE = (
    ("rx_overrun", "Frames for Linux that found no room in the store, no free descriptor, "
                   "or were not begun in time."),
    ("rx_disabled", "Frames for Linux that found receive disabled, or were given up when it "
                    "was disabled or its ring written."),
    ("rx_dropped", "Frames longer than Linux's buffer."),
    ("rx_faults", "Received frames given up for an error of the PS's port."),
    ("tx_dropped", "Linux's frames not sent: refused by `TxDma`, not as found, or a job that "
                   "cannot be cut."),
    ("tx_faults", "Linux's frames given up: a bus error, too many buffers, disabled or its ring "
                  "written within."),
    ("tx_segmented", "Segmentation jobs cut."),
    ("tx_segments", "Segments begun of them."),
)
(GEM_RX_OVERRUN, GEM_RX_DISABLED, GEM_RX_DROPPED, GEM_RX_FAULTS, GEM_TX_DROPPED, GEM_TX_FAULTS,
 GEM_TX_SEGMENTED, GEM_TX_SEGMENTS) = range(len(GEM_COUNTS_TABLE))
GEM_COUNT_SPACING = 8

# The bits of ISR, IER, IDR and IMR, by their fields.
ISR_FIELDS = (("rx_complete", GEM_ISR_RX_COMPLETE, "Receive complete."),
              ("rx_used", GEM_ISR_RX_USED, "Receive used bit read."),
              ("tx_used", GEM_ISR_TX_USED, "Transmit used bit read."),
              ("tx_complete", GEM_ISR_TX_COMPLETE, "Transmit complete."),
              ("rx_overrun", GEM_ISR_RX_OVERRUN, "Receive overrun."),
              ("bus_error", GEM_ISR_BUS_ERROR, "Bus error."))


def fields(table):
    """LiteX CSRFields of a table of (name, bit, description)."""
    return [CSRField(name, offset=bit, description=text) for name, bit, text in table]


def bit_mask(bits):
    """The number whose bits `bits` (ints) are set."""
    return sum(1 << bit for bit in bits)


class GemRegisters(LiteXModule):
    """The register block `gem`: what the macb driver reads and writes,
    the interrupt, the block's counts, `station`.

    clocks: the clocks of sys in a microsecond, for Coalesce.

    Registers (the block `gem`, GEM's offsets):
      ncr, ncfgr, nsr, dmacfg, tsr, rbqp, tbqp, rsr, isr, ier, idr, imr,
      man, hrb, hrt, sa1b, sa1t, mid, dcfg1, dcfg2, dcfg6, tx_irq_short,
      tx_irq_long; the eight counts of `counts`, a CounterBank whose
      `bus` the top level joins to the block's place.

    Records and signals, all in sys:
      station     out, net.station: what the driver asked to receive.
      irq         out, a register: the processor has an event to take.
      rx_control  out, gem.rx_control; tx_control out, gem.tx_control.
      rx_status   in, gem.rx_status; tx_status in, gem.tx_status.
      store_overrun, store_disabled   in, RxStore's pulses.
      join_late                       in, RxJoin's pulse.
      segmented, segments, segment_dropped   in, Segment's pulses.
    Every output is a register's; every input ends in a register.
    Clock domain: sys.
    """

    def __init__(self, clocks):
        """Builds the block; the parameter is the class's."""
        self.station = Record(net.station)
        self.irq = Signal()
        self.rx_control = Record(gem.rx_control)
        self.tx_control = Record(gem.tx_control)
        self.rx_status = Record(gem.rx_status)
        self.tx_status = Record(gem.tx_status)
        self.store_overrun = Signal()
        self.store_disabled = Signal()
        self.join_late = Signal()
        self.segmented = Signal()
        self.segments = Signal()
        self.segment_dropped = Signal()

        ncr = self._ncr()
        self._kept()
        self._station()
        rings = self._rings()
        self._controls(ncr, rings)
        self._constants()
        self._interrupt(clocks)
        self._status()
        self._counts()
        self._gaps()

    def _ncr(self):
        """NCR: four bits kept and read back, start and halt as pulses.
        Returns the kept bits and the two pulses, registers."""
        self.ncr = RawCSR(32, "ncr", "Network control: the two enables, start, halt.", "raw",
                          fields=fields((("loopback", 1, "Local loopback; no function."),
                                         ("rx_enable", GEM_NCR_RX_ENABLE, "Receive enable."),
                                         ("tx_enable", GEM_NCR_TX_ENABLE, "Transmit enable."),
                                         ("management", 4, "Management port; no function."),
                                         ("start", GEM_NCR_START, "Transmit start: acts."),
                                         ("halt", GEM_NCR_HALT, "Transmit halt: acts."))),
                          n=GEM_NCR)
        kept = Signal(GEM_NCR_KEPT_BITS)
        start, halt = Signal(), Signal()
        self.sync += [
            start.eq(self.ncr.re & self.ncr.r[GEM_NCR_START]),
            halt.eq(self.ncr.re & self.ncr.r[GEM_NCR_HALT]),
            If(self.ncr.re, kept.eq(self.ncr.r[GEM_NCR_KEPT:GEM_NCR_KEPT + GEM_NCR_KEPT_BITS])),
        ]
        self.comb += self.ncr.w.eq(kept << GEM_NCR_KEPT)
        return kept, start, halt

    def _kept(self):
        """The registers kept whole and read back."""
        self.ncfgr = CSRStorage(32, name="ncfgr", n=GEM_NCFGR, description="Network configuration.")
        self.dmacfg = CSRStorage(32, name="dmacfg", n=GEM_DMACFG, description="DMA configuration.")
        self.hrb = CSRStorage(32, name="hrb", n=GEM_HRB, description="Hash filter, bits 31 to 0.")
        self.hrt = CSRStorage(32, name="hrt", n=GEM_HRT, description="Hash filter, bits 63 to 32.")
        self.sa1b = CSRStorage(32, name="sa1b", n=GEM_SA1B,
                               description="The address's first four bytes, the first lowest.")
        self.sa1t = CSRStorage(16, name="sa1t", n=GEM_SA1T,
                               description="The address's last two bytes; its write takes the "
                                           "address whole.")
        self.tx_irq_short = CSRStorage(COALESCE_TIME_BITS, reset=GEM_TX_IRQ_SHORT_RESET,
                                       name="tx_irq_short", n=GEM_TX_IRQ_SHORT,
                                       description="Transmit's interrupt: microseconds without "
                                                   "a further event; 0: at once.")
        self.tx_irq_long = CSRStorage(COALESCE_TIME_BITS, reset=GEM_TX_IRQ_LONG_RESET,
                                      name="tx_irq_long", n=GEM_TX_IRQ_LONG,
                                      description="Transmit's interrupt: microseconds at most.")

    def _station(self):
        """The station: the address taken whole with SA1T's write, its
        first byte the most significant; the filter settings and the hash as they stand (ARCH-072)."""
        ncfgr = self.ncfgr.storage
        sa1b, sa1t = self.sa1b.storage, self.sa1t.storage
        mac = Signal(net.NET_MAC_BITS)
        self.sync += If(self.sa1t.re, mac.eq(Cat(sa1t[8:16], sa1t[0:8], sa1b[24:32],
                                                 sa1b[16:24], sa1b[8:16], sa1b[0:8])))
        self.comb += [
            self.station.mac.eq(mac),
            self.station.copy_all.eq(ncfgr[GEM_NCFGR_COPY_ALL]),
            self.station.no_broadcast.eq(ncfgr[GEM_NCFGR_NO_BROADCAST]),
            self.station.multicast_hash.eq(ncfgr[GEM_NCFGR_MULTICAST_HASH]),
            self.station.unicast_hash.eq(ncfgr[GEM_NCFGR_UNICAST_HASH]),
            self.station.hash.eq(Cat(self.hrb.storage, self.hrt.storage)),
        ]

    def _rings(self):
        """The rings: a write takes bits 31 to 2 and pulses `ring_set`; a
        read gives the half's pointer. Returns (ring, ring_set) of the
        receive ring, then of the transmit ring, registers."""
        rings = []
        for name, place, status in (("rbqp", GEM_RBQP, self.rx_status),
                                    ("tbqp", GEM_TBQP, self.tx_status)):
            register = RawCSR(32, name, "Written: the ring's first descriptor. Read: the "
                                        "descriptor the DMA looks at next.", "raw",
                              fields=[CSRField("ring", gem.GEM_RING_BITS, offset=GEM_RING_SHIFT,
                                               description="The descriptor's address / 4.")],
                              n=place)
            setattr(self, name, register)
            self.comb += register.w.eq(status.pointer)
            ring, ring_set = Signal(gem.GEM_RING_BITS), Signal()
            self.sync += [
                ring_set.eq(register.re),
                If(register.re, ring.eq(register.r[GEM_RING_SHIFT:])),
            ]
            rings.append((ring, ring_set))
        return rings

    def _controls(self, ncr, rings):
        """The control records, each field a register's output.

        ncr:   _ncr()'s kept bits and pulses.
        rings: _rings()'s registers."""
        kept, start, halt = ncr
        ncfgr, dmacfg = self.ncfgr.storage, self.dmacfg.storage

        # The room for a frame: the buffer size in 64 bytes less the offset,
        # derived once into a register; 0 while the size is 0.
        size = dmacfg[GEM_DMACFG_SIZE:GEM_DMACFG_SIZE + GEM_DMACFG_SIZE_BITS]
        offset = ncfgr[GEM_NCFGR_OFFSET:GEM_NCFGR_OFFSET + gem.GEM_OFFSET_BITS]
        room = Signal(gem.GEM_ROOM_BITS)
        self.sync += room.eq(Mux(size == 0, 0, (size << GEM_DMACFG_UNIT_SHIFT) - offset))

        # Each half's enable, settings and ring.
        self.comb += [
            self.rx_control.enable.eq(kept[GEM_NCR_RX_ENABLE - GEM_NCR_KEPT]),
            self.rx_control.room.eq(room),
            self.rx_control.offset.eq(offset),
            self.rx_control.checksum.eq(ncfgr[GEM_NCFGR_RX_CHECKSUM]),
            self.rx_control.ring.eq(rings[0][0]),
            self.rx_control.ring_set.eq(rings[0][1]),
            self.tx_control.enable.eq(kept[GEM_NCR_TX_ENABLE - GEM_NCR_KEPT]),
            self.tx_control.start.eq(start),
            self.tx_control.halt.eq(halt),
            self.tx_control.checksum.eq(dmacfg[GEM_DMACFG_TX_CHECKSUM]),
            self.tx_control.ring.eq(rings[1][0]),
            self.tx_control.ring_set.eq(rings[1][1]),
        ]

    def _constants(self):
        """The constants the driver decides by."""
        for name, place, value in (("nsr", GEM_NSR, GEM_NSR_VALUE),
                                   ("man", GEM_MAN, GEM_MAN_VALUE),
                                   ("mid", GEM_MID, GEM_MID_VALUE),
                                   ("dcfg1", GEM_DCFG1, GEM_DCFG1_VALUE),
                                   ("dcfg2", GEM_DCFG2, GEM_DCFG2_VALUE),
                                   ("dcfg6", GEM_DCFG6, GEM_DCFG6_VALUE)):
            setattr(self, name, CSRStatus(32, reset=value, name=name, n=place,
                                          description="A constant the driver decides by."))

    def _interrupt(self, clocks):
        """ISR, the mask with IER, IDR and IMR, Coalesce and `irq`."""
        self.isr = RawCSR(32, "isr", "Interrupt status; a written 1 clears.", "raw",
                          fields=fields(ISR_FIELDS), n=GEM_ISR)
        self.ier = RawCSR(32, "ier", "Interrupt enable: a written 1 clears the mask bit.",
                          "strobe", fields=fields(ISR_FIELDS), n=GEM_IER)
        self.idr = RawCSR(32, "idr", "Interrupt disable: a written 1 sets the mask bit.",
                          "strobe", fields=fields(ISR_FIELDS), n=GEM_IDR)
        self.imr = CSRStatus(32, reset=2**32 - 1, name="imr", n=GEM_IMR,
                             description="Interrupt mask, all ones at reset.")

        # The mask: IER clears bits, IDR sets them.
        mask = Signal(32, reset=2**32 - 1)
        self.sync += mask.eq((mask & ~self.ier.strobe) | self.idr.strobe)
        self.comb += self.imr.status.eq(mask)

        # ISR's bits: set by their events, four only while unmasked; a
        # written 1 clears, an event in that clock wins.
        overrun = self.store_overrun | self.join_late
        events = {GEM_ISR_RX_COMPLETE: self.rx_status.received,
                  GEM_ISR_RX_USED: self.rx_status.used,
                  GEM_ISR_TX_USED: self.tx_status.used,
                  GEM_ISR_TX_COMPLETE: self.tx_status.sent,
                  GEM_ISR_RX_OVERRUN: overrun,
                  GEM_ISR_BUS_ERROR: self.rx_status.fault | self.tx_status.bus_error}
        isr = Signal(32)
        for bit, event in events.items():
            setting = event if bit in GEM_ISR_SET_WHILE_MASKED else event & ~mask[bit]
            self.sync += isr[bit].eq(isr[bit] & ~(self.isr.re & self.isr.r[bit]) | setting)
        self.comb += self.isr.w.eq(isr)

        # Transmit's events wait for Coalesce; `event` is taken in front of
        # the mask, so that a frame sent while the driver polls starts
        # `quiet` again.
        unmasked = isr & ~mask
        self.coalesce = coalesce = Coalesce(clocks)
        self.comb += [
            coalesce.pending.eq((unmasked & bit_mask(GEM_ISR_COALESCED)) != 0),
            coalesce.event.eq(self.tx_status.sent | self.tx_status.used),
            coalesce.short.eq(self.tx_irq_short.storage),
            coalesce.long.eq(self.tx_irq_long.storage),
        ]
        self.sync += self.irq.eq(((unmasked & bit_mask(GEM_ISR_AT_ONCE)) != 0) |
                                 (coalesce.pending & coalesce.due))

    def _status(self):
        """TSR and RSR: bits set by events, cleared by a written 1,
        whatever the mask; TSR's bit 3 is live."""
        self.tsr = RawCSR(32, "tsr", "Transmit status; a written 1 clears.", "raw",
                          fields=fields((("used", GEM_TSR_USED, "Used bit read."),
                                         ("go", GEM_TSR_GO, "Transmit go, live."),
                                         ("complete", GEM_TSR_COMPLETE, "Transmit complete."))),
                          n=GEM_TSR)
        self.rsr = RawCSR(32, "rsr", "Receive status; a written 1 clears.", "raw",
                          fields=fields((("not_available", GEM_RSR_NOT_AVAILABLE,
                                          "Buffer not available."),
                                         ("received", GEM_RSR_RECEIVED, "Frame received."),
                                         ("overrun", GEM_RSR_OVERRUN, "Receive overrun."))),
                          n=GEM_RSR)
        for register, events in (
                (self.tsr, {GEM_TSR_USED: self.tx_status.used,
                            GEM_TSR_COMPLETE: self.tx_status.sent}),
                (self.rsr, {GEM_RSR_NOT_AVAILABLE: self.rx_status.used,
                            GEM_RSR_RECEIVED: self.rx_status.received,
                            GEM_RSR_OVERRUN: self.store_overrun | self.join_late})):
            bits = Signal(32)
            for bit, event in events.items():
                self.sync += bits[bit].eq(bits[bit] & ~(register.re & register.r[bit]) | event)
            live = self.tx_status.going << GEM_TSR_GO if register is self.tsr else 0
            self.comb += register.w.eq(bits | live)

    def _counts(self):
        """The eight counts in one CounterBank, each module's events on an
        input of its own, one event at a time."""
        # The bank's inputs by their names, each its events: a pulse and
        # the count it adds to.
        rx, tx = self.rx_status, self.tx_status
        inputs = {
            "rx_store": ((self.store_overrun, GEM_RX_OVERRUN), (self.store_disabled, GEM_RX_DISABLED)),
            "rx_join": ((self.join_late, GEM_RX_OVERRUN),),
            "rx_dma": ((rx.used, GEM_RX_OVERRUN), (rx.too_long, GEM_RX_DROPPED),
                       (rx.disabled, GEM_RX_DISABLED), (rx.fault, GEM_RX_FAULTS)),
            "tx_dma": ((tx.dropped, GEM_TX_DROPPED), (tx.fault, GEM_TX_FAULTS)),
            "segment": ((self.segmented, GEM_TX_SEGMENTED), (self.segment_dropped, GEM_TX_DROPPED)),
            "segment_segments": ((self.segments, GEM_TX_SEGMENTS),),
        }
        names = [(name, text, GEM_COUNTS + k) for k, (name, text) in enumerate(GEM_COUNTS_TABLE)]
        self.counts = bank = CounterBank(names, [(name, 1) for name in inputs], GEM_COUNT_SPACING)

        # Each input, by its name: valid with any of its events, the index
        # of the one.
        for name, events in inputs.items():
            port = bank.events[name]
            index = 0
            for pulse, count in reversed(events):
                index = Mux(pulse, count, index)
            self.comb += [
                port.valid.eq(reduce(or_, (pulse for pulse, _ in events))),
                port.index.eq(index),
                port.amount.eq(1),
            ]

    def _gaps(self):
        """The library's CSRGap at every place below 0x400 that no register
        takes, the counts' places among them: each reads 0 through LiteX's
        bank and is in no exported file."""
        taken = {csr.n for csr in self.__dict__.values() if hasattr(csr, "n")
                 and isinstance(csr, (RawCSR, CSRStorage, CSRStatus))}
        free = [place for place in range(GEM_PLACES) if place not in taken]
        runs = []
        for place in free:
            if runs and runs[-1][0] + runs[-1][1] == place:
                runs[-1][1] += 1
            else:
                runs.append([place, 1])
        for first, count in runs:
            setattr(self, f"gap{first}", CSRGap(count, first))
