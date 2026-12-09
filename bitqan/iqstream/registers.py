#
# registers.py: the IQ stream's register block iq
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
# The IQ stream's registers' module: the register block `iq`, its counts in sys
# and its build constants. Every register has its place `n`, without a gap
# (SCOPE-003).
# What reaches the datapath of a register is a register's output
# (REG-001, REG-002): the three receive settings go to the
# SettingLatch of row 30 and are committed by `iq_apply` (REG-003,
# ARCH-056); `iq_idle_ms` and `iq_tx_enable` are their storage.
# Seven counts are EventCounters, fewer than a CounterBank takes
# (ARCH-074).

from migen import Cat, If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRConstant, CSRStatus, CSRStorage

from bitqan.common.event_counter import EVENT_COUNT_BITS, EventCounter
from bitqan.common.raw_csr import RawCSR
from bitqan.iqstream.layouts import IQ_FREE_KB_BITS, IQ_RX_SETS_RESET, IQ_SETS_BITS
from bitqan.iqstream.beat import BEAT_IDLE_BITS
from bitqan.rfic.layouts import RFIC_CHANNELS

# `iq_idle_ms`'s reset value: 100 ms.
IQ_IDLE_MS_RESET = 100

# A count fed by two pulses, which may fall into one clock.
IQ_TWO_PULSES = (2,)

# The registers' places, in their order.
(IQ_N_RX_CHANNELS, IQ_N_RX_SETS, IQ_N_IDLE_MS, IQ_N_TX_ENABLE, IQ_N_TX_FREE_KB, IQ_N_TX_FAULT,
 IQ_N_RX_PACKETS, IQ_N_RX_HELD, IQ_N_TX_UNKNOWN, IQ_N_TX_PACKETS, IQ_N_TX_LATE, IQ_N_TX_OVERFLOW,
 IQ_N_DUPLEX, IQ_N_RX_DROPPED, IQ_N_TX_FLUSHED, IQ_N_TX_DISABLED, IQ_N_APPLY) = range(17)


class Registers(LiteXModule):
    """The register block `iq`.

    Registers, each at its place: iq_rx_channels,
              iq_rx_sets, iq_idle_ms, iq_tx_enable, iq_tx_free_kb,
              iq_tx_fault, iq_rx_packets, iq_rx_held,
              iq_tx_unknown, iq_tx_packets, iq_tx_late, iq_tx_overflow,
              iq_duplex, iq_rx_dropped, iq_tx_flushed, iq_tx_disabled,
              iq_apply; the build constants ring_base and ring_size.
    Signals, all in sys:
      out: the storages of rx_channels, rx_sets and duplex: the three
           settings as written, the SettingLatch's `i`; `commit`: one
           clock, bit 0 of iq_apply written with 1, a register; `idle`
           and `enable`: the storage of iq_idle_ms and iq_tx_enable.
      in:  `free_kb`, `fault`: the ring's space and the flush's fault.
           The events, each one clock: `packets` (a sample packet whole in
           the queue), `held`, `refused`, `queue_dropped`, `unknown`,
           `disabled`, `check_overflow`, `ring_overflow`, `taken`.
           `played_count`, `late_count`: the counts of row 33.
           `latch`: one clock, iq_tx_flushed takes its value.
    Streams: none. Clock domains: one, `sys`.

    ring_base, ring_size: the ring's place and size, the build constants.
    """

    def __init__(self, ring_base, ring_size):
        """Builds the register block; the parameters are the class's."""
        self._settings()
        self._status()
        self._counts()
        self.ring_base = CSRConstant(ring_base)
        self.ring_size = CSRConstant(ring_size)

    def _settings(self):
        """The five settings and the commit register, and what the block
        takes of them."""
        self.rx_channels = CSRStorage(RFIC_CHANNELS, n=IQ_N_RX_CHANNELS, description=(
            "Channels received: bit 0 RX1, bit 1 RX2. 0: receive off. Applied by iq_apply."))
        self.rx_sets = CSRStorage(IQ_SETS_BITS, reset=IQ_RX_SETS_RESET, n=IQ_N_RX_SETS, description=(
            "Sets in a receive packet. 0: no packet. Applied by iq_apply."))
        self.idle_ms = CSRStorage(BEAT_IDLE_BITS, reset=IQ_IDLE_MS_RESET, n=IQ_N_IDLE_MS, description=(
            "Milliseconds without a packet before a header-only one. 0: never."))
        self.tx_enable = CSRStorage(1, n=IQ_N_TX_ENABLE,
                                    description="Transmit from the ring. 0 empties it.")
        self.duplex = CSRStorage(1, n=IQ_N_DUPLEX, description=(
            "Full duplex: receive follows transmit, packet for packet. Applied by iq_apply."))
        self.apply = RawCSR(1, "apply", (
            "Bit 0: apply iq_rx_channels, iq_rx_sets and iq_duplex as they stand. Reads 0."),
            "strobe", n=IQ_N_APPLY)

        # Towards the block: the commit's pulse (a register: RawCSR's
        # strobe), the two settings' storage, registers themselves
        # (REG-001).
        self.commit = self.apply.strobe[0]
        self.idle = self.idle_ms.storage
        self.enable = self.tx_enable.storage

    def _status(self):
        """The two statuses."""
        self.tx_free_kb = CSRStatus(IQ_FREE_KB_BITS, n=IQ_N_TX_FREE_KB, description=(
            "The ring's free space as every header announces it, in units of 1 024 bytes; "
            "0xFFFF is that much or more; 0 while transmit does not run."))
        self.tx_fault = CSRStatus(1, n=IQ_N_TX_FAULT, description=(
            "The ring's port answered with an error; cleared by iq_tx_enable 0."))
        self.free_kb = Signal(IQ_FREE_KB_BITS)
        self.fault = Signal()
        self.comb += [
            self.tx_free_kb.status.eq(self.free_kb),
            self.tx_fault.status.eq(self.fault),
        ]

    def _counts(self):
        """The counts: seven EventCounters in sys, the two of row 33, and
        iq_tx_flushed taken at `latch`."""
        def count(name, place, description):
            """A count's status register."""
            status = CSRStatus(EVENT_COUNT_BITS, n=place, name=name, description=description)
            setattr(self, name, status)
            return status.status

        # The events.
        for name in ("packets", "held", "refused", "queue_dropped", "unknown", "disabled",
                     "check_overflow", "ring_overflow", "taken", "latch"):
            setattr(self, name, Signal(name=name))
        self.played_count = Signal(EVENT_COUNT_BITS)
        self.late_count = Signal(EVENT_COUNT_BITS)

        # One event a count, or two that may fall into one clock and each
        # count (EventCounter's summed pulses).
        single = [("rx_packets", IQ_N_RX_PACKETS, self.packets,
                   "Sample packets whole in the queue and handed to the slot."),
                  ("rx_held", IQ_N_RX_HELD, self.held,
                   "Sample packets not sent for want of the host's space."),
                  ("tx_unknown", IQ_N_TX_UNKNOWN, self.unknown, "Payloads to the board that were not sound."),
                  ("tx_disabled", IQ_N_TX_DISABLED, self.disabled,
                   "Sample packets that arrived while transmit did not run.")]
        double = [("tx_overflow", IQ_N_TX_OVERFLOW, (self.check_overflow, self.ring_overflow),
                   "Sample packets that found no room: in the skid, or in the ring."),
                  ("rx_dropped", IQ_N_RX_DROPPED, (self.refused, self.queue_dropped),
                   "Payloads begun and not handed to the slot.")]
        for name, place, event, description in single:
            counter = EventCounter()
            self.add_module(name=f"{name}_counter", module=counter)
            self.comb += [counter.event.eq(event), count(name, place, description).eq(counter.count[0])]
        for name, place, (one, two), description in double:
            counter = EventCounter(events=IQ_TWO_PULSES)
            self.add_module(name=f"{name}_counter", module=counter)
            self.comb += [
                counter.event.eq(Cat(one, two)),
                count(name, place, description).eq(counter.count[0]),
            ]

        # The packets the ring took in: a count no register shows.
        self.taken_counter = EventCounter()
        self.comb += self.taken_counter.event.eq(self.taken)

        # The two counts of the port's clock.
        self.comb += [
            count("tx_packets", IQ_N_TX_PACKETS, "Packets played to their last set.").eq(self.played_count),
            count("tx_late", IQ_N_TX_LATE, "Packets expired, or cut for a set that was not there in time.")
            .eq(self.late_count),
        ]

        # iq_tx_flushed at `latch`: taken, less played, less late, modulo
        # 2^32, one register between the two subtractions.
        flushed = count("tx_flushed", IQ_N_TX_FLUSHED,
                        "Packets taken into the ring and emptied when transmit stopped.")
        kept = Signal(EVENT_COUNT_BITS)
        value = Signal(EVENT_COUNT_BITS)
        self.comb += flushed.eq(value)
        self.sync += [
            kept.eq(self.taken_counter.count[0] - self.played_count),
            If(self.latch, value.eq(kept - self.late_count)),
        ]
