#
# rgmii_rx.py: the RGMII receive lines as a stream of bytes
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
# RGMIIReceive: the five receive lines, behind their delay, as a stream of
# bytes with a frame's end, and the two things only this module sees: that a
# frame came, and that it had 1 to 4 bytes behind its start delimiter. Part of
# the port's own PHY (ARCH-033); all in eth_rx.
#
# The input cells' o1 is the sample of the rising edge that began the
# clock, o2 that of the falling edge before it. A byte is a pair of
# samples: pairing 0 takes the rising edge's with the falling edge's behind
# it (RGMII's); pairing 1 a falling edge's with the next rising edge's,
# which is what capturing on the inverted clock gives (the eye scan's
# second half). Of RX_CTL the pair's first sample is DV, its second DV xor
# ER; of RXD the first is the byte's bits 3 to 0, the second bits 7 to 4.
#
# The fragment's watch follows LiteEth's two checks to the letter: the
# preamble check passes on at the first 0xd5 that is not a frame's last
# byte, and the CRC check gives no word for four bytes or fewer behind it.
# So a frame the watch counts is one the core delivers nothing of, and
# never one it counts as a preamble error.

from migen import Cat, ClockSignal, If, Module, Mux, Signal
from litex.build.io import DDRInput
from litex.soc.interconnect import stream

from bitqan.phy.layouts import PHY_BYTE_BITS, phy_bytes

# The lines: RX_CTL in bit 0, RXD0 to RXD3 in bits 1 to 4.
RGMII_RX_LINES = 5

# The start delimiter; a fragment has 1 to RGMII_RX_FRAGMENT_MAX bytes
# behind it; the count of bytes behind it stops at RGMII_RX_BEHIND_STOP.
RGMII_RX_SFD = 0xd5
RGMII_RX_FRAGMENT_MAX = 4
RGMII_RX_BEHIND_STOP = 5


class RGMIIReceive(Module):
    """The RGMII receive lines as bytes, in eth_rx.

    Signals:
        delayed (5, in, no clock): the lines behind EyeScan's delay: bit 0
                   RX_CTL, bits 1 to 4 RXD0 to RXD3.
        pairing (1, in, eth_rx): 0 a rising edge's sample with the falling
                   edge's behind it; 1 a falling edge's with the next rising
                   edge's. From row 6's crossing.
        frame_end (1, out, eth_rx): high in the clock of a frame's last
                   byte (`source.valid` and `source.last`): row 5's first
                   event.
        fragment (1, out, eth_rx): high for one clock behind a frame that
                   had 1 to 4 bytes behind its start delimiter, a register:
                   row 5's second event.

    Streams:
        source (phy_bytes, out, eth_rx): a byte in every clock of a frame;
                   never waits: its `ready` is neither driven nor read.
                   `data` the byte, `error` with a byte during which the PHY
                   signalled a receive error, `be` 1, `last` with the last
                   byte of a burst of RX_CTL. Every burst is a frame.

    No register block. Clock domain: eth_rx. A byte is offered in the
    third clock after the rising edge that took its low nibble (pairing 1:
    the second after the one that took its high nibble).
    """

    def __init__(self):
        """Builds the receive side; it has no parameters."""
        self.delayed = Signal(RGMII_RX_LINES)
        self.pairing = Signal()
        self.frame_end = Signal()
        self.fragment = Signal()
        self.source = source = stream.Endpoint(phy_bytes)

        # The input cells on the five lines: their outputs are the cells'
        # registers and have no reset (RST-001).
        rise = Signal(RGMII_RX_LINES, reset_less=True)
        fall = Signal(RGMII_RX_LINES, reset_less=True)
        self.specials += DDRInput(self.delayed, rise, fall, ClockSignal("eth_rx"))

        # Step 1: the rising edge's sample, one clock later.
        rise_before = Signal(RGMII_RX_LINES, reset_less=True)
        self.sync.eth_rx += rise_before.eq(rise)

        # Step 2: the pair of the clock, by `pairing`.
        first = Signal(RGMII_RX_LINES)
        second = Signal(RGMII_RX_LINES)
        self.comb += [
            first.eq(Mux(self.pairing, fall, rise_before)),
            second.eq(Mux(self.pairing, rise, fall)),
        ]
        pair_dv = first[0]

        # Step 3, stage A: the byte, DV, and ER (DV and not the second
        # sample of RX_CTL).
        byte = Signal(PHY_BYTE_BITS, reset_less=True)
        dv = Signal()
        er = Signal(reset_less=True)
        self.sync.eth_rx += [
            byte.eq(Cat(first[1:], second[1:])),
            dv.eq(pair_dv),
            er.eq(pair_dv & (second[0] == 0)),
        ]

        # Step 4, stage B: the source's registers; `last` is stage A's DV
        # with no DV in the pair behind it (IF-002: a register, where
        # LiteEth's PHY makes it from the cell's output in the same clock).
        self.sync.eth_rx += [
            source.valid.eq(dv),
            source.data.eq(byte),
            source.error.eq(er),
            source.last.eq(dv & (pair_dv == 0)),
        ]
        self.comb += [
            source.be.eq(1),
            self.frame_end.eq(source.valid & source.last),
        ]

        # Step 5, the fragment's watch on stage B's bytes: `seen` from the
        # first 0xd5 that is not the frame's last byte, `behind` the bytes
        # since, stopping at RGMII_RX_BEHIND_STOP; behind the frame's last
        # byte `fragment` if that byte was the first to the fourth.
        seen = Signal()
        behind = Signal(max=RGMII_RX_BEHIND_STOP + 1, reset_less=True)
        self.sync.eth_rx += [
            self.fragment.eq(0),
            If(source.valid,
                If(source.last,
                    self.fragment.eq(seen & (behind < RGMII_RX_FRAGMENT_MAX)),
                    seen.eq(0),
                ).Elif((seen == 0) & (source.data == RGMII_RX_SFD),
                    seen.eq(1),
                    behind.eq(0),
                ).Elif(seen & (behind != RGMII_RX_BEHIND_STOP),
                    behind.eq(behind + 1),
                ),
            ),
        ]
