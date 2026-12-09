#
# core.py: LiteEth's MAC core, as the Ethernet port builds it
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
# LiteEth's LiteEthMACCore with every option written out (COMP-004). The core
# is used as it is: nothing inside it is changed (COMP-002). Its stages run a
# byte wide in the PHY's clocks (ARCH-016); in sys it is its two crossing
# queues, LiteEthMACCDC, rows 1 and 2, with a register behind each queue's
# memory (IF-002). No frame is stored in it (ARCH-010).
#
# The PHY object has none of the attributes by which a PHY overrides the
# core (with_preamble_crc, with_padding, with_store_and_forward,
# integrated_ifg_inserter, tx_gap_cycles), and its clocks are below
# LiteEth's 200 MHz limit, so the core adds no pipeline stage of its own
# choosing.

from types import SimpleNamespace

from liteeth.common import eth_mtu_jumboframe
from liteeth.mac.core import LiteEthMACCore

from bitqan.phy.layouts import PHY_BYTE_BITS, PHY_WORD_BITS, RGMII_CLK_FREQ

# The crossing queues' depth: LiteEth's default.
CORE_CDC_DEPTH = 32


def ethernet_core(source, sink):
    """LiteEth's MAC core with the port's options.

    source: the PHY's received bytes (layout phy_bytes, eth_rx), the core's
            PHY-side input.
    sink:   the PHY's bytes to send (layout phy_bytes, eth_tx), the core's
            PHY-side output.
    Returns the LiteEthMACCore. Its `source` and `sink` are streams of
    phy_words in sys; its registers are preamble_crc and, in rx_datapath,
    preamble_errors and crc_errors."""
    phy = SimpleNamespace(source=source, sink=sink, dw=PHY_BYTE_BITS,
                          rx_clk_freq=RGMII_CLK_FREQ, tx_clk_freq=RGMII_CLK_FREQ)
    return LiteEthMACCore(
        phy=phy,
        dw=PHY_WORD_BITS,
        with_sys_datapath=False,
        with_preamble_crc=True,
        with_padding=True,
        tx_cdc_depth=CORE_CDC_DEPTH,
        tx_cdc_buffered=True,
        rx_cdc_depth=CORE_CDC_DEPTH,
        rx_cdc_buffered=True,
        eth_mtu=eth_mtu_jumboframe,
        with_store_and_forward=False,
    )
