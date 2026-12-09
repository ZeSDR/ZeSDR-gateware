#
# port.py: the Ethernet port, its eight modules joined, its crossings held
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
# EthernetPort: frames between the RGMII pins and sys (REQ-NET-003,
# REQ-NET-008, REQ-NET-009, REQ-DEV-007, REQ-BRD-008). It joins the eight
# modules, each of one domain, and holds what lies between their clocks: every
# crossing of the block and LiteEth's core (MOD-003, ARCH-080). It has no logic
# of its own.
#
#   row 5        EventCounter from eth_rx: frames and fragments
#   row 6        BitCrossing sys -> eth_rx: the pairing, one copy for all
#                five lines (CDC-004)
#   row 7        BitCrossing from no clock: MDIO's pin
#   row 8        ResetCrossing: eth_rx's reset, from sys's
#   row 9        ResetCrossing: eth_tx's reset, from the PLL's lock
#   row 39       BitCrossing eth_tx -> sys: eth_tx's reset net, for MAC
#   rows 1 to 4, 10 to 13
#                inside LiteEth's core, declared as upstream_crossings
#
# Both resets are on a global buffer: both domains have a datapath. No
# register resets either domain, and none reaches the PHY's reset pin
# (ARCH-005). The board's facts reach the port through BoardInterface,
# passed on by System unread; none has a default here.

from migen import Cat, ResetSignal, Signal
from migen.fhdl.specials import Tristate
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.bit_crossing import BitCrossing
from bitqan.common.crossing_list import CrossingRow
from bitqan.common.event_counter import EventCounter
from bitqan.common.reset_crossing import ResetCrossing
from bitqan.net import frame as net
from bitqan.phy.clocks import RGMIIClocks
from bitqan.phy.core import ethernet_core
from bitqan.phy.counters import EthernetCounters
from bitqan.phy.eye import EyeScan
from bitqan.phy.mac import MAC
from bitqan.phy.mdio import MDIOMaster
from bitqan.phy.rgmii_rx import RGMIIReceive
from bitqan.phy.rgmii_tx import RGMIITransmit
from bitqan.phy.setup import PHYSetup

# Row 5: the two events of eth_rx.
PORT_RX_EVENTS = 2

# The crossings' queues' word: data 32, be 4, error 4, first, last.
PORT_QUEUE_BITS = 42

# The crossings inside LiteEth's core: rows 1 and 2, its queues; 3 and 4, its
# two error pulses; 10 to 13, its queues' reset levels. A row's `upstream` is
# the class of LiteEth's that holds the mechanism, and its place the datapath
# that holds that module; rows 11 and 13 are LiteEthMACCDC's (ARCH-034). The
# two pulses' rows name the core, which holds Migen's synchronisers itself: a
# source of the gateware names no crossing mechanism outside the library's
# shells.
PORT_CDC = "LiteEthMACCDC"
PORT_CORE = "LiteEthMACCore"
PORT_UPSTREAM_CROSSINGS = (
    CrossingRow("stream", "eth_rx", "sys", PORT_QUEUE_BITS, "core.rx_datapath", PORT_CDC),
    CrossingRow("stream", "sys", "eth_tx", PORT_QUEUE_BITS, "core.tx_datapath", PORT_CDC),
    CrossingRow("pulse", "eth_rx", "sys", 1, "core.rx_datapath.preamble_error", PORT_CORE),
    CrossingRow("pulse", "eth_rx", "sys", 1, "core.rx_datapath.crc_error", PORT_CORE),
    CrossingRow("bit", "sys", "eth_rx", 1, "core.rx_datapath.read_reset", PORT_CDC),
    CrossingRow("bit", "eth_rx", "sys", 1, "core.rx_datapath.ext_rst_to", PORT_CDC),
    CrossingRow("bit", "eth_tx", "sys", 1, "core.tx_datapath.read_reset", PORT_CDC),
    CrossingRow("bit", "sys", "eth_tx", 1, "core.tx_datapath.ext_rst_to", PORT_CDC),
)

class EthernetPort(LiteXModule):
    """Frames between the RGMII pins and sys.

    Parameters (the board's facts, from BoardInterface, and sys's rate):
        pads:           the pads `eth`: reset, MDC, MDIO, RX_CTL, RXD,
                        TX_CTL, TXD.
        clock_pads:     the pads `eth_clocks`: RXC, TXC.
        rx_tap:         the built receive tap.
        delay_clk_freq: the delay reference's frequency.
        delay_group:    the delay group of the RGMII pins' I/O bank.
        delay_ready:    that bank's reference is ready, crossed into sys
                        (row 16, the board's).
        sys_clk_freq:   the frequency of sys, the library's SYS_CLK_FREQ.
        phy_address:    the PHY's MDIO address.
        setup_delay:    seconds before the PHY answers MDIO after reset.
        speed_grade:    the part's speed grade, for the PLL.

    Streams:
        wire_rx (net.frame, arriving, out, sys): received frames; never
                        waits; no facts. MAC's source.
        wire_tx (net.frame, wire, in, sys): frames to send; the core's sink
                        itself; `error` and the facts are not read.

    Registers: none of its own. `register_blocks` names its four blocks:
    mdio, rgmii_rx_eye, eth_counters, ethmac. `upstream_crossings` holds
    the core's eight rows. Clock domains: it makes eth_rx and eth_tx; its
    modules run in eth_rx, eth_tx and sys.
    """

    def __init__(self, pads, clock_pads, rx_tap, delay_clk_freq, delay_group, delay_ready,
                 sys_clk_freq, phy_address, setup_delay, speed_grade):
        """Builds the port; the parameters are the class's."""
        self.wire_tx = wire_tx = stream.Endpoint(net.frame)

        # The eight modules, each of one domain.
        self.clocks = clocks = RGMIIClocks(clock_pads, pads, speed_grade)
        self.rx = rx = RGMIIReceive()
        self.tx = tx = RGMIITransmit(pads, clock_pads)
        self.mac = mac = MAC()
        self.eye = eye = EyeScan(pads, rx_tap, delay_clk_freq, delay_group)
        self.mdio = mdio = MDIOMaster(pads, sys_clk_freq)
        self.setup = setup = PHYSetup(sys_clk_freq, phy_address, setup_delay)
        self.counters = counters = EthernetCounters()
        self.wire_rx = mac.wire_rx

        # LiteEth's core between the PHY's two modules and MAC; wire_tx is
        # its sink, and MAC watches the handshake (rows 1 to 4, 10 to 13).
        self.core = core = ethernet_core(rx.source, tx.sink)
        self.comb += [
            core.source.connect(mac.sink),
            wire_tx.connect(core.sink, keep={"valid", "ready", "last", "data", "be"}),
            mac.watch.valid.eq(wire_tx.valid),
            mac.watch.last.eq(wire_tx.last),
            mac.watch.ready.eq(wire_tx.ready),
        ]

        # Row 8: eth_rx's reset from sys's; row 9: eth_tx's from the PLL's
        # lock; both on a global buffer.
        self.rx_reset = ResetCrossing(clocks.cd_eth_rx, "sys")
        self.tx_reset = ResetCrossing(clocks.cd_eth_tx, None, active_low=True)
        self.comb += [
            self.rx_reset.reset.eq(ResetSignal("sys")),
            self.tx_reset.reset.eq(clocks.locked),
        ]

        # The receive lines through the delay into RGMIIReceive; row 6 the
        # pairing.
        self.pairing = BitCrossing("sys", "eth_rx", i=eye.align.storage)
        self.comb += [
            rx.delayed.eq(eye.delayed),
            rx.pairing.eq(self.pairing.o),
            eye.ready.eq(delay_ready),
            eye.counts.raw_bits().eq(counters.counts.raw_bits()),
        ]

        # Row 5: frames and fragments, counted in eth_rx.
        self.rx_events = EventCounter(cd="eth_rx", events=PORT_RX_EVENTS)
        self.comb += [
            self.rx_events.event.eq(Cat(rx.frame_end, rx.fragment)),
            counters.rx_frames_count.eq(self.rx_events.count[0]),
            counters.rx_fragments_count.eq(self.rx_events.count[1]),
        ]

        # Row 39: eth_tx's reset net, for MAC's count of frames dropped.
        self.tx_in_reset = BitCrossing("eth_tx", "sys", i=ResetSignal("eth_tx"))
        self.comb += mac.tx_in_reset.eq(self.tx_in_reset.o)

        # The counters' inputs: MAC's events and the core's two counts.
        datapath = core.rx_datapath
        self.comb += [
            counters.rx_good_event.eq(mac.rx_good),
            counters.tx_frame_event.eq(mac.tx_frame),
            counters.tx_dropped_event.eq(mac.tx_dropped),
            counters.preamble_errors.eq(datapath.preamble_errors.status),
            counters.crc_errors.eq(datapath.crc_errors.status),
        ]

        # MDIO: the pad's three-state buffer, row 7 its input; the set-up
        # through the master.
        mdio_in = Signal()
        self.specials += Tristate(pads.mdio, mdio.o, mdio.oe, mdio_in)
        self.mdio_in = BitCrossing(None, "sys", i=mdio_in)
        self.comb += [
            mdio.i.eq(self.mdio_in.o),
            setup.request.connect(mdio.request),
            mdio.reply.connect(setup.reply),
            mdio.setup.raw_bits().eq(setup.setup.raw_bits()),
        ]

        # What System takes: the register blocks, left out of the port's
        # own collection, and the core's crossings.
        self.register_blocks = {"mdio": mdio, "rgmii_rx_eye": eye, "eth_counters": counters,
                                "ethmac": core}
        self.autocsr_exclude = {"mdio", "eye", "counters", "core"}
        self.upstream_crossings = PORT_UPSTREAM_CROSSINGS
