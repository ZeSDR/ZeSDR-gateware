#
# lvds.py: the LVDS front end: the port's clocks and its two modules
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
#
# The data port's LvdsPins, its front end (ARCH-132): the AD936x's 16 LVDS
# pairs, a sample in two cycles of DATA_CLK as four pieces of 6 bits,
# gathered into one word a clock of rfic, DATA_CLK divided by two. It has
# no logic of its own: it makes the clocks and joins LvdsCells, its
# serialisers and the transmit ranks, and LvdsGather, of rfic (MOD-003).
#
# The clocks ("The front end's clocks"): DATA_CLK, on the clock-capable
# pair of the bank that holds all 16 pairs, drives a BUFIO, rfic_ddr, the
# serialisers' CLK, and a BUFR dividing by two, their CLKDIV, which a BUFG
# carries on as rfic. The three are DATA_CLK's edges from one pad, one
# clock family: Vivado derives the BUFR's division itself and times every
# path between CLKDIV and rfic as synchronous; no crossing component
# stands between them (CDC-001), only registers face each other (IF-002),
# and no constraint of the design's own is needed. rfic_ddr has no logic
# of the fabric and no reset.
#
# The DATA_CLK the front end is timed for is RFIC_CLOCK_MAX_HZ, 250 MHz,
# with rfic at 125 MHz (ARCH-029): no parameter.

from migen import ClockDomain, Instance
from litex.gen import LiteXModule

from bitqan.rfic.layouts import (RFIC_CLOCK_MAX_HZ, RFIC_DDR_DOMAIN, RFIC_DOMAIN,
                                 RFIC_LVDS_LINES, rfic_period_ns)
from bitqan.rfic.lvds_cells import LvdsCells
from bitqan.rfic.lvds_gather import LvdsGather

# The cycles of DATA_CLK in a clock of rfic: the BUFR's division.
RFIC_LVDS_CYCLES = 2


class LvdsPins(LiteXModule):
    """The LVDS front end: the port's clocks, and its two modules joined.

    Parameters:
        pads: the board's pad record ad9361_rfic, its data pins as pairs
              (LvdsCells').

    Streams:
        port_rx (layouts.port_rx, out, rfic): the gathered word,
            LvdsGather's registers; `split` where its phase steps.
        port_tx (layouts.port_tx, in, rfic): the word to send, registers of
            Transmit, into LvdsCells' ranks.

    Signals:
        cd_rfic: the clock domain rfic, DATA_CLK divided by two by the
            BUFR, on a BUFG; its reset is DataPort's (row 17).
        cd_rfic_ddr: the clock domain rfic_ddr, DATA_CLK on the BUFIO, the
            serialisers' clock alone, with no reset.
        rx_lines (7, out, none): the receive lines behind their input
            buffers, for the delay; rx_frame is bit 6.
        rx_delayed (7, in, none): the same lines, delayed, into the
            deserialisers.
        fb_run (1, in, rfic): FB_CLK runs, a register of FbClock.
        beat (1, out, rfic): a register inverted in every clock of rfic,
            without a reset.

    The front end's facts that DataPort takes, as class attributes:
    RX_LINES, the receive delay's lines; DATA_CLK_SHIFT, 1, as rfic is half
    of DATA_CLK; PIN_DOMAIN, rfic_ddr, the domain whose clock is DATA_CLK
    at its pin; PERIODS, each domain's period in ns.

    No register of the bus. Clock domains: rfic_ddr and rfic, which it
    makes.
    """

    RX_LINES = RFIC_LVDS_LINES
    DATA_CLK_SHIFT = 1
    PIN_DOMAIN = RFIC_DDR_DOMAIN
    PERIODS = {RFIC_DDR_DOMAIN: rfic_period_ns(RFIC_CLOCK_MAX_HZ),
               RFIC_DOMAIN: rfic_period_ns(RFIC_CLOCK_MAX_HZ, RFIC_LVDS_CYCLES)}

    def __init__(self, pads):
        """Builds the front end; the parameter is the class's."""
        self.cd_rfic_ddr = ClockDomain(RFIC_DDR_DOMAIN, reset_less=True)
        self.cd_rfic = ClockDomain(RFIC_DOMAIN)
        self.cells = cells = LvdsCells(pads)
        self.gather = gather = LvdsGather()

        # The clocks from DATA_CLK's input buffer, no logic in their path
        # (TIME-003): rfic_ddr on the BUFIO; the BUFR's division, the
        # serialisers' CLKDIV, and rfic, that division on a BUFG.
        self.specials += [
            Instance("BUFIO", i_I=cells.data_clk, o_O=self.cd_rfic_ddr.clk),
            Instance("BUFR", p_BUFR_DIVIDE=str(RFIC_LVDS_CYCLES), p_SIM_DEVICE="7SERIES",
                     i_I=cells.data_clk, i_CE=1, i_CLR=0, o_O=cells.div_clk),
            Instance("BUFG", i_I=cells.div_clk, o_O=self.cd_rfic.clk),
        ]

        # The two modules joined: the words to the gather, its phase back
        # to the ranks, registers each way.
        self.comb += [
            gather.word.raw_bits().eq(cells.word.raw_bits()),
            cells.phase.eq(gather.phase),
        ]

        # The front end's interface, which DataPort takes.
        self.port_rx = gather.port_rx
        self.port_tx = cells.port_tx
        self.rx_lines = cells.rx_lines
        self.rx_delayed = cells.rx_delayed
        self.fb_run = cells.fb_run
        self.beat = gather.beat
