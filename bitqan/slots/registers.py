#
# registers.py: SlotRegisters, the register block slot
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
# SlotRegisters, the register block `slot`: a slot's four settings and its
# clear, the commit register slot_apply, the build constants, and the block's
# 64 counts in one CounterBank (ARCH-074). A slot's settings take effect
# together when its bit of slot_apply is written (REG-003, ARCH-056), through a
# SettingLatch a slot; what the datapath takes of them is derived here once,
# into registers (REG-001), and every derived register of a slot changes in the
# clock its committed set does (ARCH-072).
#
# The clocks of a commit: the bus writes slot_apply in clock A; the
# RawCSR's strobe is high in A + 1; registered once more it is the
# latches' commit in A + 2 (REG-002); the committed set and every
# derived register of the slot are in force from A + 3; `listening` a
# clock later.
#
# The places. A slot's registers are the block's own attributes, named
# `<n>_<register>`, at their words. LiteX's `n` counts registers,
# not words: a register of two words (remote_mac) moves every later one
# by a word, so each register's `n` is its word less the extra words of
# the wide registers in front of it. The counts' words are gaps of
# LiteX's bank, which read 0; the bank answers there on its own port.

from functools import reduce
from operator import or_

from migen import Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRConstant, CSRStorage

from bitqan.common.counter_bank import CounterBank
from bitqan.common.raw_csr import RawCSR
from bitqan.common.reserved import CSRGap
from bitqan.common.setting_latch import SettingLatch
from bitqan.net.frame import (NET_IP_BITS, NET_LENGTH_BITS, NET_LINUX_IP, NET_MAC_BITS,
                              NET_ONBOARD_PREFIX, NET_PORT_BITS, NET_SLOT_COUNT, claims,
                              identity, onboard_mac, slot_entry)
from bitqan.slots import roles
from bitqan.slots.headers import SLOT_UDP_HEADERS_SIZE
from bitqan.slots.layouts import (SLOT_AMOUNT_BITS, SLOT_COUNTS, SLOT_EVENT_SPACING, slot_status,
                                  slots_values_rx, slots_values_tx)
from bitqan.slots.roles import SLOT_SENDERS

# The block's layout in words: 16 a slot, its counts from word 8; words up
# to SLOT_APPLY_WORD free for slots that are not built; the commit register.
SLOT_WORDS = 16
SLOT_FREE_WORDS = 2             # A slot's two free words, 6 and 7.
SLOT_COUNTS_WORD = 8            # A slot's eight counts.
SLOT_APPLY_WORD = 256

# The bank's inputs, in its order, with the width of their amounts; their
# spacing is SLOT_EVENT_SPACING.
SLOT_EVENT_INPUTS = (("store", 1), ("rx", 1), ("rx_bytes", SLOT_AMOUNT_BITS), ("tx", 1),
                     ("tx_bytes", SLOT_AMOUNT_BITS), ("test", SLOT_AMOUNT_BITS))

# A slot's four settings: name, width, reset value.
SLOT_SETTINGS = (("port", NET_PORT_BITS, 0), ("remote_ip", NET_IP_BITS, 0),
                 ("remote_port", NET_PORT_BITS, 0), ("remote_mac", NET_MAC_BITS, 0))
SLOT_DESCRIPTIONS = {
    "port": "The slot's UDP port on the board. 0: the slot is off.",
    "remote_ip": "Its remote's IPv4 address; 192.0.2.1: Linux on the board.",
    "remote_port": "Its remote's UDP port.",
    "remote_mac": "Its remote's MAC address: bits 31 to 0 in the first word, 47 to 32 in "
                  "the second.",
}
SLOT_COUNT_DESCRIPTIONS = (
    "Payloads delivered to the slot's user, or to nobody.",
    "Their bytes.",
    "Sound frames not from the slot's remote.",
    "Frames that found no room, or were not sound.",
    "Payloads sent, to the wire or to Linux.",
    "Their bytes.",
    "Payloads not sent: refused by the slot, or lost by its user inside the block.",
    "Frames with a wrong IPv4 header or UDP checksum.",
)

# The on-board range's bits in an address: its upper 24.
SLOT_PREFIX_SHIFT = 8


def in_range(address):
    """Whether an IPv4 address is in the on-board range 192.0.2.0/24.

    address: 32 bits, a Migen value. Returns a 1-bit expression."""
    return address[SLOT_PREFIX_SHIFT:] == NET_ONBOARD_PREFIX


def payload_of(packet):
    """The largest payload of an IP packet's limit: 28 bytes less, and 0
    for a limit below 28. The one place the 28 is subtracted.

    packet: a limit in bytes of an IP packet, 16 bits, a Migen value.
    Returns a 16-bit expression."""
    return Mux(packet < SLOT_UDP_HEADERS_SIZE, 0, packet - SLOT_UDP_HEADERS_SIZE)


class SlotRegisters(LiteXModule):
    """The register block `slot`: settings, commits, derived values, counts.

    Registers (prefixed by the block's name `slot`):
      <n>_port, <n>_remote_ip, <n>_remote_port, <n>_remote_mac
                 CSRStorage, read back as written; committed by slot_apply.
      <n>_clear  RawCSR strobe: a write of 1 clears slot n's eight counts.
      <n>_<count> the eight counts, words of the bank (`bank.registers`).
      apply      RawCSR strobe, 8 bits: bit n commits slot n's settings.
      constants  count, udp_headers, test, iq, downmix, spectrum.

    Records and signals, all in sys:
      identity   in, bitqan.net's identity: the board's address and limits.
      claims     out, bitqan.net's claims: per slot its committed port and
                 its side.
      status     out, a dict of slot to slot_status, for each sending slot.
      values_rx  out, slots_values_rx, to the Unwrap.
      values_tx  out, slots_values_tx, to the Wrap.
      listening  out: some slot's claimed port is not 0.
      events     in, a dict of input name to the bank's event sink (never
                 waits): store, rx, rx_bytes, tx, tx_bytes, test.
      bank.bus   the counts on LiteX's CSR bus, within the block's place.

    Parameters:
      users      the slots whose user the build has, by their roles'
                 numbers: a slot of SLOT_SENDERS not among them has its
                 `set` and its claimed port the constant 0 (ARCH-131).

    Clock domain: sys.
    """

    def __init__(self, users):
        """Builds the block; the parameter is the class's."""
        self.users = users
        self.identity = Record(identity)
        self.claims = Record(claims)
        self.status = {n: Record(slot_status) for n in SLOT_SENDERS}
        self.values_rx = Record(slots_values_rx)
        self.values_tx = Record(slots_values_tx)
        self.listening = Signal()

        # The registers at their words, the latches, and the commits.
        commit = self._registers()

        # The values derived once: the limits and the board's address,
        # registered, then each slot's record.
        payload_wire = Signal(NET_LENGTH_BITS)
        payload_local = Signal(NET_LENGTH_BITS)
        mac_r = Signal(NET_MAC_BITS, reset_less=True)
        ip_r = Signal(NET_IP_BITS, reset_less=True)
        smaller = Mux(self.identity.sdr_packet < self.identity.linux_packet,
                      self.identity.sdr_packet, self.identity.linux_packet)
        self.sync += [
            payload_wire.eq(payload_of(self.identity.sdr_packet)),
            payload_local.eq(payload_of(smaller)),
            mac_r.eq(self.identity.mac),
            ip_r.eq(self.identity.ip),
        ]
        self.comb += [
            self.values_tx.mac.eq(mac_r),
            self.values_tx.ip.eq(ip_r),
            self.values_tx.local_mac.eq(onboard_mac(mac_r)),
        ]
        for n in range(NET_SLOT_COUNT):
            self._slot(n, commit[n], payload_wire, payload_local)

        # Some slot listens: a port claimed, a clock behind the claims.
        self.sync += self.listening.eq(reduce(or_, [slot_entry(self.claims, n).port != 0
                                                    for n in range(NET_SLOT_COUNT)]))

        # The counts.
        self._counts()

    def _registers(self):
        """Declares the slots' registers, the gaps and slot_apply at their
        words, a latch a slot, and the constants. Returns the
        latches' commits, a signal of a bit a slot: slot_apply's strobe,
        registered once (REG-002)."""
        item = 0
        self.latches = []
        self.clears = []
        for n in range(NET_SLOT_COUNT):
            # The four settings, then the clear, at words 16 n to 16 n + 5.
            latch = SettingLatch(SLOT_SETTINGS, "sys", "sys", with_apply=False)
            setattr(self.submodules, f"latch{n}", latch)
            self.latches.append(latch)
            for name, width, reset in SLOT_SETTINGS:
                register = CSRStorage(width, reset=reset, name=f"{n}_{name}", n=item,
                                      description=SLOT_DESCRIPTIONS[name])
                setattr(self, f"{n}_{name}", register)
                self.comb += getattr(latch.i, name).eq(register.storage)
                item += 1
            clear = RawCSR(1, f"{n}_clear", "A write of 1 clears the slot's eight counts.",
                           "strobe", n=item)
            setattr(self, f"{n}_clear", clear)
            self.clears.append(clear)
            item += 1

            # Its two free words and its counts' eight: gaps of LiteX's bank.
            setattr(self, f"{n}_free", CSRGap(SLOT_FREE_WORDS, n=item))
            item += SLOT_FREE_WORDS
            setattr(self, f"{n}_counts", CSRGap(len(SLOT_COUNTS), n=item))
            item += len(SLOT_COUNTS)

        # The words of the slots that are not built, then slot_apply.
        free = SLOT_APPLY_WORD - SLOT_WORDS * NET_SLOT_COUNT
        self.free = CSRGap(free, n=item)
        item += free
        self.apply = RawCSR(NET_SLOT_COUNT, "apply", "A write commits the four settings of "
                            "each slot whose bit is 1: bit n, slot n.", "strobe", n=item)

        # The build constants.
        self.count = CSRConstant(NET_SLOT_COUNT, name="count")
        self.udp_headers = CSRConstant(SLOT_UDP_HEADERS_SIZE, name="udp_headers")
        self.test = CSRConstant(roles.SLOT_TEST, name="test")
        self.iq = CSRConstant(roles.SLOT_IQ, name="iq")
        self.downmix = CSRConstant(roles.SLOT_DOWNMIX, name="downmix")
        self.spectrum = CSRConstant(roles.SLOT_SPECTRUM, name="spectrum")

        # REG-002: the commit reaches the latches through a register.
        commit = Signal(NET_SLOT_COUNT)
        self.sync += commit.eq(self.apply.strobe)
        for n, latch in enumerate(self.latches):
            self.comb += latch.commit.eq(commit[n])
        return commit

    def _slot(self, n, commit, payload_wire, payload_local):
        """Derives slot n's registers and fills its entries of the records.

        n:      the slot.
        commit: its latch's commit, a 1-bit signal.
        payload_wire, payload_local: the two limits of a payload,
                registers."""
        latch = self.latches[n]

        # ARCH-072: in the clock of a commit the rules read the settings
        # as the latch takes them, so a derived register changes with the
        # committed set.
        taken = {name: Mux(commit, getattr(latch.i, name), getattr(latch.o, name))
                 for name, _, _ in SLOT_SETTINGS}

        # `local`: bound to Linux. `set`: it can send (REQ-NET-005).
        # ARCH-131: a slot whose user the build leaves out stays off,
        # whatever its committed set: never set, claiming no port, so
        # that no classifier claims a frame for it.
        left_out = n in SLOT_SENDERS and n not in self.users
        local = Signal()
        is_set = Signal()
        claimed = 0 if left_out else latch.o.port
        mac, ip = self.identity.mac, self.identity.ip
        to_linux = taken["remote_ip"] == NET_LINUX_IP
        to_computer = ((ip != 0) & (taken["remote_mac"] != 0) & (taken["remote_ip"] != 0) &
                       ~in_range(taken["remote_ip"]) & ~in_range(ip))
        self.sync += local.eq(to_linux)
        if not left_out:
            self.sync += is_set.eq((mac != 0) & (taken["port"] != 0) &
                                   (taken["remote_port"] != 0) & (to_linux | to_computer))

        # `max_payload`: one level of logic behind registers (ARCH-030).
        max_payload = Signal(NET_LENGTH_BITS)
        self.comb += max_payload.eq(Mux(local, payload_local, payload_wire))

        # The records' entries of the slot.
        claim = slot_entry(self.claims, n)
        rx = slot_entry(self.values_rx, n)
        self.comb += [
            claim.port.eq(claimed),
            claim.local.eq(local),
            rx.remote_ip.eq(latch.o.remote_ip),
            rx.remote_port.eq(latch.o.remote_port),
            rx.max_payload.eq(max_payload),
        ]
        if n in SLOT_SENDERS:
            tx = slot_entry(self.values_tx, n)
            self.comb += [
                tx.port.eq(latch.o.port),
                tx.remote_mac.eq(latch.o.remote_mac),
                tx.remote_ip.eq(latch.o.remote_ip),
                tx.remote_port.eq(latch.o.remote_port),
                tx.local.eq(local),
                tx.set.eq(is_set),
                tx.max_payload.eq(max_payload),
                self.status[n].set.eq(is_set),
                self.status[n].max_payload.eq(max_payload),
            ]

    def _counts(self):
        """The bank of 64 counts, eight a slot at its words 8 to 15, the
        slots as its groups; a slot's clear registered once into its
        group's clear (REG-002)."""
        names = [(f"{n}_{count}", SLOT_COUNT_DESCRIPTIONS[k],
                  SLOT_WORDS * n + SLOT_COUNTS_WORD + k)
                 for n in range(NET_SLOT_COUNT) for k, count in enumerate(SLOT_COUNTS)]
        groups = [(f"slot{n}", [len(SLOT_COUNTS) * n + k for k in range(len(SLOT_COUNTS))])
                  for n in range(NET_SLOT_COUNT)]
        self.bank = CounterBank(names, SLOT_EVENT_INPUTS, SLOT_EVENT_SPACING, groups)
        self.events = self.bank.events
        clear = Signal(NET_SLOT_COUNT)
        self.sync += [clear[n].eq(self.clears[n].strobe) for n in range(NET_SLOT_COUNT)]
        self.comb += self.bank.clear.eq(clear)
