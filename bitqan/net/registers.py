#
# registers.py: Registers, the register block net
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
# The shared path's register block `net`: its six settings, each derived once,
# in registers, into what the datapath takes (REG-001); the commit of the two
# bursts, `net_apply` (REG-003, ARCH-056); its eight counts in the one
# CounterBank (ARCH-074); its six constants. No other module reads a register's
# storage.
#
#   n   register                   reaches the datapath as
#   0   net_ip                     ip, ip_set, identity.ip
#   1   net_mtu                    port_frame_max: min(mtu, 9 000) + 14
#   2   net_sdr_burst              slots_burst, as net_apply committed it
#   3   net_linux_burst            linux_burst, 0 made 1, as committed
#   4   net_linux_mtu              linux_frame_max, identity.linux_packet
#   5   net_sdr_mtu                identity.sdr_packet
#   6   net_apply                  the commit of the two bursts
#   7   the eight counts, to 14, in the order of the outcomes
#
# Every output but the two bursts follows its input by one clock, in every
# clock; a value and its "set" bit change in the same clock. The bursts
# change together, in the clock after the commit's pulse, and never
# without it; after reset 0 and 1 are in force without a commit.

from migen import Mux, Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRConstant, CSRStorage

from bitqan.common.counter_bank import CounterBank
from bitqan.common.raw_csr import RawCSR
from bitqan.common.setting_latch import SettingLatch
from bitqan.net import frame as net
from bitqan.net import layouts as shared

# The registers' places in the block.
NET_REG_IP = 0
NET_REG_MTU = 1
NET_REG_SDR_BURST = 2
NET_REG_LINUX_BURST = 3
NET_REG_LINUX_MTU = 4
NET_REG_SDR_MTU = 5
NET_REG_APPLY = 6
NET_REG_COUNTS = NET_REG_APPLY + 1      # Without a gap (SCOPE-003).

# Linux's burst after reset, and what a written 0 counts as: Linux always
# has a share.
NET_LINUX_BURST_RESET = 1

# The counts, in the bank's order (frame.py's NET_COUNT_*): name and
# description; their places follow from NET_REG_COUNTS.
NET_COUNT_NAMES = (
    ("rx_errors", "Frames the MAC delivers marked bad: a wrong check sequence, a receive "
                  "error of the PHY, fewer than 60 bytes."),
    ("rx_filtered", "Frames not asked for by Linux's driver."),
    ("rx_local_dropped", "Frames from the wire naming 192.0.2.0/24."),
    ("rx_oversize", "Frames longer than the port's limit."),
    ("linux_rx_dropped", "Frames for Linux longer than Linux's limit."),
    ("linux_tx_dropped", "Linux's frames longer than Linux's limit."),
    ("linux_tx_local_dropped", "Linux's frames naming 192.0.2.0/24, claimed by no slot."),
    ("local_to_slots", "Linux's frames claimed for a slot on the board."),
)

# The bank's two inputs, an event of one bit each, and their spacing: two
# frames end at least two clocks apart on wire_rx, and a counted frame from
# Linux has four words at least.
NET_COUNT_INPUTS = (("rx", 1), ("tx", 1))
NET_COUNT_SPACING = 2


def capped(value, ceiling, extra=0):
    """A limit as the datapath takes it: `value` no more than `ceiling`,
    then `extra` added.

    value: a register's storage. ceiling, extra: ints.
    Returns an expression."""
    return Mux(value > ceiling, ceiling, value) + extra


class Registers(LiteXModule):
    """The register block `net`: its settings derived for the datapath,
    the bursts' commit, the counts and the constants.

    Registers: the block's table above, LiteX's `CSRStorage`s and the
              library's `RawCSR` (`apply`), each an attribute
              `reg_<register>` named `<register>`; the counts are
              words of `bank`, a CounterBank whose `bus` the top level
              decodes and whose `registers` the export writes. Constants:
              `linux_ip`, `sdr_ip`; the three limits' ceilings
              `port_packet_max`, `linux_packet_max`, `sdr_packet_max`;
              `burst_bits`, the width of a burst (ARCH-081).
    Streams:  `events["rx"]` (the receive classifier's events) and
              `events["tx"]` (the transmit store's), the bank's inputs by
              their names in NET_COUNT_INPUTS, of `shared.count_event`;
              never wait.
    Signals:  in: `station_mac`, `station`'s `mac`, from Linux's MAC.
              out, each a register: `mac`, `mac_set`, `onboard_mac` (the
              slots' MAC on the on-board link, from `mac`), `ip`, `ip_set`,
              `port_frame_max`, `linux_frame_max`, `slots_burst`,
              `linux_burst`; `identity`, a Record of `net.identity`, to
              the slots.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the block; it has no parameter."""
        self.station_mac = Signal(net.NET_MAC_BITS)
        self._settings()
        self._derived()
        self._bursts()
        self._counts()

    def _settings(self):
        """The six settings, the commit register and the six constants,
        each at its place."""
        reset = net.NET_PACKET_RESET
        self.reg_ip = CSRStorage(net.NET_IP_BITS, name="ip", n=NET_REG_IP, description=(
            "The board's IPv4 address, 10.0.0.5 as 0x0a000005; 0: not set."))
        self.reg_mtu = CSRStorage(net.NET_LENGTH_BITS, reset=reset, name="mtu", n=NET_REG_MTU,
                                  description=(
            "The largest IP packet received at all, in bytes; above 9 000 it counts as 9 000."))
        self.reg_sdr_burst = CSRStorage(shared.NET_BURST_BITS, name="sdr_burst", n=NET_REG_SDR_BURST,
                                        description=(
            "Frames of the slots in a row while Linux waits; in force with net_apply."))
        self.reg_linux_burst = CSRStorage(shared.NET_BURST_BITS, reset=NET_LINUX_BURST_RESET,
                                          name="linux_burst", n=NET_REG_LINUX_BURST,
                                          description=(
            "Frames of Linux in a row while the slots wait; 0 counts as 1; in force with "
            "net_apply."))
        self.reg_linux_mtu = CSRStorage(net.NET_LENGTH_BITS, reset=reset, name="linux_mtu",
                                        n=NET_REG_LINUX_MTU, description=(
            "The largest IP packet to and from Linux; above 9 000 as 9 000."))
        self.reg_sdr_mtu = CSRStorage(net.NET_LENGTH_BITS, reset=reset, name="sdr_mtu",
                                      n=NET_REG_SDR_MTU, description=(
            "The largest IP packet to and from the slots; above 9 000 as 9 000."))
        self.reg_apply = RawCSR(1, "apply", (
            "Bit 0, written 1: net_sdr_burst and net_linux_burst as they stand take effect "
            "together. Reads 0."), "strobe", n=NET_REG_APPLY)
        self.linux_ip = CSRConstant(net.NET_LINUX_IP, name="linux_ip")
        self.sdr_ip = CSRConstant(net.NET_SDR_IP, name="sdr_ip")

        # What software checks a limit and a burst by, from the numbers
        # the datapath caps them with: one source each (ARCH-081).
        self.port_packet_max = CSRConstant(net.NET_PORT_PACKET_MAX, name="port_packet_max")
        self.linux_packet_max = CSRConstant(net.NET_LINUX_PACKET_MAX, name="linux_packet_max")
        self.sdr_packet_max = CSRConstant(net.NET_SDR_PACKET_MAX, name="sdr_packet_max")
        self.burst_bits = CSRConstant(shared.NET_BURST_BITS, name="burst_bits")

    def _derived(self):
        """What the datapath takes of the four settings without a commit,
        and of Linux's MAC: registers that follow by one clock, a value
        with its "set" bit, the on-board MAC with them (REG-001)."""
        self.mac = Signal(net.NET_MAC_BITS)
        self.mac_set = Signal()
        self.onboard_mac = Signal(net.NET_MAC_BITS)
        self.ip = Signal(net.NET_IP_BITS)
        self.ip_set = Signal()
        header = net.NET_ETH_HEADER_SIZE
        self.port_frame_max = Signal(net.NET_LENGTH_BITS, reset=net.NET_PACKET_RESET + header)
        self.linux_frame_max = Signal(net.NET_LENGTH_BITS, reset=net.NET_PACKET_RESET + header)
        self.identity = Record(net.identity)
        sdr_packet = Signal(net.NET_LENGTH_BITS, reset=net.NET_PACKET_RESET)
        linux_packet = Signal(net.NET_LENGTH_BITS, reset=net.NET_PACKET_RESET)
        self.sync += [
            self.mac.eq(self.station_mac),
            self.mac_set.eq(self.station_mac != 0),
            self.onboard_mac.eq(net.onboard_mac(self.station_mac)),
            self.ip.eq(self.reg_ip.storage),
            self.ip_set.eq(self.reg_ip.storage != 0),
            self.port_frame_max.eq(capped(self.reg_mtu.storage, net.NET_PORT_PACKET_MAX, header)),
            self.linux_frame_max.eq(capped(self.reg_linux_mtu.storage, net.NET_LINUX_PACKET_MAX,
                                           header)),
            sdr_packet.eq(capped(self.reg_sdr_mtu.storage, net.NET_SDR_PACKET_MAX)),
            linux_packet.eq(capped(self.reg_linux_mtu.storage, net.NET_LINUX_PACKET_MAX)),
        ]

        # identity: the slots' record, each field one register.
        self.comb += [
            self.identity.mac.eq(self.mac),
            self.identity.ip.eq(self.ip),
            self.identity.sdr_packet.eq(sdr_packet),
            self.identity.linux_packet.eq(linux_packet),
        ]

    def _bursts(self):
        """The two bursts, one set: the library's SettingLatch in one
        domain, committed by bit 0 of net_apply and in force at once; its
        inputs are registers, Linux's burst with 0 made 1 in front of it
        (REG-003, ARCH-056)."""
        linux_written = Signal(shared.NET_BURST_BITS, reset=NET_LINUX_BURST_RESET)
        self.sync += linux_written.eq(Mux(self.reg_linux_burst.storage == 0,
                                          NET_LINUX_BURST_RESET, self.reg_linux_burst.storage))
        self.latch = SettingLatch([("slots", shared.NET_BURST_BITS, 0),
                                   ("linux", shared.NET_BURST_BITS, NET_LINUX_BURST_RESET)],
                                  "sys", "sys", with_apply=False)
        self.slots_burst = self.latch.o.slots
        self.linux_burst = self.latch.o.linux
        self.comb += [
            self.latch.i.slots.eq(self.reg_sdr_burst.storage),
            self.latch.i.linux.eq(linux_written),
            self.latch.commit.eq(self.reg_apply.strobe[0]),
        ]

    def _counts(self):
        """The eight counts in one CounterBank: no group and no clear
        (REQ-NET-009); input 0 the receive classifier's events,
        input 1 the transmit store's."""
        names = [(name, description, NET_REG_COUNTS + number)
                 for number, (name, description) in enumerate(NET_COUNT_NAMES)]
        self.bank = CounterBank(names, NET_COUNT_INPUTS, NET_COUNT_SPACING)
        self.events = self.bank.events
