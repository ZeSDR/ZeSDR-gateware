#
# counters.py: the Ethernet port's counts, the block eth_counters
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
# EthernetCounters (its registers, "eth_counters"): the port's counts for
# software, and the three the eye scan takes. The JTAG tool reads the block by
# name and every register of it as a counter (ARCH-053): the five it knows are
# at places 0 to 4, and the port's two losses are appended behind them
# (ARCH-054, REQ-NET-009).
#
# The events of sys count in EventCounters; the two counts of eth_rx come
# counted from row 5's EventCounter, which EthernetPort holds; the core's
# two error counts are its registers' values. With the eye scan's loads
# the port has four counts in sys, fewer than the eight from which a block
# keeps a CounterBank (ARCH-074). All are 32 bits, 0 after a reset of
# sys, and wrap.

from migen import Record, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRStatus

from bitqan.common.event_counter import EVENT_COUNT_BITS, EventCounter
from bitqan.phy.layouts import counts

# The block's registers in their places: name and description.
COUNTERS_REGISTERS = [
    ("rx_frames", "Bursts of RX_CTL: frames from the PHY."),
    ("rx_good", "Frames out on wire_rx without error."),
    ("rx_preamble_errors", "A view of ethmac_rx_datapath_preamble_errors."),
    ("rx_crc_errors", "A view of ethmac_rx_datapath_crc_errors."),
    ("tx_frames", "Frames taken on wire_tx."),
    ("rx_fragments", "A loss: frames with 1 to 4 bytes behind their delimiter."),
    ("tx_dropped", "A loss: frames taken while eth_tx was in reset."),
]


class EthernetCounters(LiteXModule):
    """The port's counts, in sys.

    Signals (all in sys):
        rx_frames, rx_fragments (32 each, in): row 5's two counts.
        rx_good, tx_frame, tx_dropped (1 each, in): MAC's three events.
        preamble_errors, crc_errors (32 each, in): the core's two counts.
        counts (record counts, out): `frames` is rx_frames as it comes,
                 `good` the count of rx_good, `bad` the sum of the two error
                 counts through a register, one clock behind them.

    Registers (the block eth_counters): rx_frames (0), rx_good (1),
    rx_preamble_errors (2), rx_crc_errors (3), tx_frames (4),
    rx_fragments (5), tx_dropped (6). Clock domain: sys. A count shows an
    event of sys 2 clocks later.
    """

    def __init__(self):
        """Builds the counters; it has no parameters."""
        self.rx_frames_count = Signal(EVENT_COUNT_BITS)
        self.rx_fragments_count = Signal(EVENT_COUNT_BITS)
        self.rx_good_event = Signal()
        self.tx_frame_event = Signal()
        self.tx_dropped_event = Signal()
        self.preamble_errors = Signal(EVENT_COUNT_BITS)
        self.crc_errors = Signal(EVENT_COUNT_BITS)
        self.counts = Record(counts)

        # The three events of sys, each in an EventCounter of its own.
        self.good = EventCounter()
        self.tx = EventCounter()
        self.dropped = EventCounter()
        self.comb += [
            self.good.event.eq(self.rx_good_event),
            self.tx.event.eq(self.tx_frame_event),
            self.dropped.event.eq(self.tx_dropped_event),
        ]

        # The seven registers, each showing its count.
        shown = {
            "rx_frames": self.rx_frames_count,
            "rx_good": self.good.count[0],
            "rx_preamble_errors": self.preamble_errors,
            "rx_crc_errors": self.crc_errors,
            "tx_frames": self.tx.count[0],
            "rx_fragments": self.rx_fragments_count,
            "tx_dropped": self.dropped.count[0],
        }
        for place, (name, description) in enumerate(COUNTERS_REGISTERS):
            register = CSRStatus(EVENT_COUNT_BITS, n=place, name=name, description=description)
            setattr(self, name, register)
            self.comb += register.status.eq(shown[name])

        # The eye scan's three: frames and good as they are, bad the sum.
        self.comb += [
            self.counts.frames.eq(self.rx_frames_count),
            self.counts.good.eq(self.good.count[0]),
        ]
        self.sync += self.counts.bad.eq(self.preamble_errors + self.crc_errors)
