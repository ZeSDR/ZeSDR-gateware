#
# lvds_cells.py: the LVDS front end's buffers and serialisers, and its rank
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
# The data port's LvdsCells, of its front end (ARCH-132): the 16 pairs'
# differential buffers, an ISERDESE2 per receive line and an OSERDESE2 per
# transmit line, and the transmit side's two ranks in rfic.
#
# Each of the six data lines carries a 6-bit piece on each edge of
# DATA_CLK; a sample of 12 bits is two pieces, its most significant bits
# first, and one channel's sample, I and Q, is four pieces in two cycles
# (UG-570, figures 79 to 81). The serialisers run on DATA_CLK through the
# bank's BUFIO, their CLK, and on DATA_CLK divided by two through its
# BUFR, their CLKDIV, which a BUFG carries on as rfic: a word of the
# serialisers is a clock of rfic, two cycles of DATA_CLK, four pieces a
# line.
#
# Receive: an ISERDESE2 per line, DDR, four pieces a word, its input the
# line delayed (DDLY): the word, t0 to t3 in the order they were taken,
# is its outputs Q4 to Q1, Q4 taken on a rising edge of DATA_CLK
# (assumed; the board's test sequence shows it). The gather pairs the
# pieces into cycles.
#
# Transmit: an OSERDESE2 per line, DDR, four pieces to one, D1 first. A
# word of port_tx leaves as its first cycle's pieces, the most
# significant, with TX_FRAME frame_i, then its second's with frame_q;
# FB_CLK is fb_run, 0, fb_run, 0, through the same kind of cell. In phase
# 1 of the gather the serialisers take a word's two cycles; in phase 0
# the second cycle of the word before and the first of this one, a cycle
# of DATA_CLK later, so that the delay through the port is the same in
# both phases (REQ-IQ-005).
#
# The serialisers are reset with rfic, whose reset is released in step
# with CLKDIV once DATA_CLK runs, after every release of the chip. The
# module's two ranks, in rfic, have no reset (RST-001). Every input of the
# serialisers is a register (IF-002).

from migen import ClockSignal, Instance, Mux, Record, ResetSignal, Signal
from litex.build.io import DifferentialInput, DifferentialOutput
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.rfic.layouts import (RFIC_DDR_DOMAIN, RFIC_DOMAIN, RFIC_LVDS_LINES,
                                 RFIC_LVDS_PIECE_BITS, RFIC_LVDS_WORD_PIECES, lvds_word,
                                 port_tx)

# A cycle's transmit pieces: I's piece, Q's, TX_FRAME through the cycle,
# and FB_CLK's run.
RFIC_LVDS_TX_CYCLE = [
    ("i", RFIC_LVDS_PIECE_BITS), ("q", RFIC_LVDS_PIECE_BITS),
    ("frame", 1), ("run", 1),
]

# The serialisers' setting: DDR, four pieces a word.
RFIC_LVDS_SERDES_RATE = "DDR"


class LvdsCells(LiteXModule):
    """The LVDS pins' buffers and serialisers, and the transmit side's
    ranks.

    Parameters:
        pads: the board's pad record ad9361_rfic, its data pins as pairs:
              rx_clk, rx_frame, rx_data (6), tx_clk, tx_frame, tx_data (6),
              each with _p and _n.

    Streams:
        port_tx (layouts.port_tx, in, rfic): the word to send, registers
            of Transmit; `valid`, `ready` and `split` are not used.

    Signals:
        data_clk (1, out, none): DATA_CLK behind its input buffer, for
            LvdsPins' clock buffers.
        div_clk (1, in, none): DATA_CLK divided by two, the BUFR's output:
            the serialisers' CLKDIV.
        rx_lines (7, out, none): the receive lines behind their input
            buffers, for the delay; rx_frame is bit 6.
        rx_delayed (7, in, none): the same lines, delayed, into the
            deserialisers.
        word (layouts.lvds_word, out, rfic): the deserialisers' outputs,
            registers of CLKDIV, one clock family with rfic.
        phase (1, in, rfic): LvdsGather's register: which two cycles make
            a word.
        fb_run (1, in, rfic): FB_CLK runs, a register of FbClock.

    No register of the bus. Clock domains: rfic for its ranks; the
    serialisers on rfic_ddr, through the BUFIO, and on div_clk.
    """

    def __init__(self, pads):
        """Builds the cells; the parameter is the class's."""
        self.data_clk = Signal()
        self.div_clk = Signal()
        self.rx_lines = Signal(RFIC_LVDS_LINES)
        self.rx_delayed = Signal(RFIC_LVDS_LINES)
        self.word = Record(lvds_word)
        self.phase = Signal()
        self.port_tx = stream.Endpoint(port_tx)
        self.fb_run = Signal()
        io_clk = ClockSignal(RFIC_DDR_DOMAIN)
        reset = ResetSignal(RFIC_DOMAIN)

        # DATA_CLK and the seven receive lines behind their differential
        # input buffers, their termination the board's pins' (ARCH-128).
        rx_p = [pads.rx_data_p[k] for k in range(RFIC_LVDS_PIECE_BITS)] + [pads.rx_frame_p]
        rx_n = [pads.rx_data_n[k] for k in range(RFIC_LVDS_PIECE_BITS)] + [pads.rx_frame_n]
        self.specials += DifferentialInput(pads.rx_clk_p, pads.rx_clk_n, self.data_clk)
        self.specials += [DifferentialInput(p, n, self.rx_lines[k])
                          for k, (p, n) in enumerate(zip(rx_p, rx_n))]

        # Receive: a deserialiser per delayed line; its Q4 to Q1, oldest
        # first, are the word's t0 to t3.
        words = [getattr(self.word, f"t{n}") for n in range(RFIC_LVDS_WORD_PIECES)]
        for line in range(RFIC_LVDS_LINES):
            self.specials += Instance("ISERDESE2",
                p_DATA_RATE=RFIC_LVDS_SERDES_RATE, p_DATA_WIDTH=RFIC_LVDS_WORD_PIECES,
                p_INTERFACE_TYPE="NETWORKING", p_IOBDELAY="IFD", p_NUM_CE=1,
                p_SERDES_MODE="MASTER", p_OFB_USED="FALSE",
                i_CLK=io_clk, i_CLKB=~io_clk, i_CLKDIV=self.div_clk, i_RST=reset,
                i_CE1=1, i_CE2=1, i_DDLY=self.rx_delayed[line], i_BITSLIP=0,
                i_OCLK=0, i_OCLKB=0, i_OFB=0, i_DYNCLKDIVSEL=0, i_DYNCLKSEL=0,
                i_SHIFTIN1=0, i_SHIFTIN2=0,
                o_Q4=words[0][line], o_Q3=words[1][line], o_Q2=words[2][line],
                o_Q1=words[3][line])

        # Transmit: a word's two cycles, the first the most significant
        # pieces with frame_i, FB_CLK's run with each.
        tx = self.port_tx
        first, second = Record(RFIC_LVDS_TX_CYCLE), Record(RFIC_LVDS_TX_CYCLE)
        self.comb += [
            first.i.eq(tx.i[RFIC_LVDS_PIECE_BITS:]), first.q.eq(tx.q[RFIC_LVDS_PIECE_BITS:]),
            first.frame.eq(tx.frame_i), first.run.eq(self.fb_run),
            second.i.eq(tx.i[:RFIC_LVDS_PIECE_BITS]), second.q.eq(tx.q[:RFIC_LVDS_PIECE_BITS]),
            second.frame.eq(tx.frame_q), second.run.eq(self.fb_run),
        ]

        # The ranks: `held` keeps the word before's second cycle; the
        # serialisers take the word's two cycles in phase 1, in phase 0
        # the held cycle and the word's first, a cycle later.
        held = Record(RFIC_LVDS_TX_CYCLE)
        early, late = Record(RFIC_LVDS_TX_CYCLE), Record(RFIC_LVDS_TX_CYCLE)
        sync = getattr(self.sync, RFIC_DOMAIN)
        sync += [
            held.raw_bits().eq(second.raw_bits()),
            early.raw_bits().eq(Mux(self.phase, first.raw_bits(), held.raw_bits())),
            late.raw_bits().eq(Mux(self.phase, second.raw_bits(), first.raw_bits())),
        ]

        # The serialisers from the ranks: a data line's I piece and Q
        # piece of each cycle, TX_FRAME through each cycle, FB_CLK the run
        # and 0 in each; each into its differential output buffer.
        lines = [((early.i[k], early.q[k], late.i[k], late.q[k]),
                  pads.tx_data_p[k], pads.tx_data_n[k]) for k in range(RFIC_LVDS_PIECE_BITS)]
        lines += [((early.frame, early.frame, late.frame, late.frame),
                   pads.tx_frame_p, pads.tx_frame_n),
                  ((early.run, 0, late.run, 0), pads.tx_clk_p, pads.tx_clk_n)]
        for pieces, p, n in lines:
            line = Signal()
            self.specials += [
                Instance("OSERDESE2",
                    p_DATA_RATE_OQ=RFIC_LVDS_SERDES_RATE, p_DATA_RATE_TQ="BUF",
                    p_DATA_WIDTH=RFIC_LVDS_WORD_PIECES, p_TRISTATE_WIDTH=1,
                    p_SERDES_MODE="MASTER",
                    i_CLK=io_clk, i_CLKDIV=self.div_clk, i_RST=reset, i_OCE=1,
                    i_D1=pieces[0], i_D2=pieces[1], i_D3=pieces[2], i_D4=pieces[3],
                    i_D5=0, i_D6=0, i_D7=0, i_D8=0, i_TCE=0, i_T1=0, i_T2=0, i_T3=0,
                    i_T4=0, i_TBYTEIN=0, i_SHIFTIN1=0, i_SHIFTIN2=0, o_OQ=line),
                DifferentialOutput(line, p, n),
            ]
