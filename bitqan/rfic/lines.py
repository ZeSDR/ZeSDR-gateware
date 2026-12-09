#
# lines.py: the PS's lines, the enable bits and the band at the control pads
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
# The data port's ControlLines: wiring, and one gate a pad where two sources
# meet. No pad passes a register of the fabric (REQ-RAD-002): each path is a
# level that software or a block sets and holds, in an untimed pin group with a
# false path (ARCH-007), and none is timed. It is the one module of the block
# with paths that enter and leave it without a register.
#
# The outputs have no tri-state buffer: the PS's GPIO data bits are 0 from
# power-up until Linux sets them, so RESETB is low and the chip in reset
# from power-up until a session starts (REQ-BRD-008). PowerOnHold's
# register holds RESETB low as well for its span after the PL's
# configuration, whatever the PS's line says (ARCH-095). The PS's line 0
# itself leaves the module for row 18, with no logic behind it (CDC-002).

from migen import Module, Mux, Record, Signal

from bitqan.rfic.layouts import PS_LINE_OUT, PS_LINES, RFIC_BAND_BITS, band, ps_lines

# The control lines the spectrum engine's band may take: CTRL_IN1 to 3, the
# lines where the chip takes a fast-lock profile's number.
RFIC_BAND_CTRL = slice(1, 1 + RFIC_BAND_BITS)


def ps_line(lines, name):
    """One of the PS's output lines, by its name in PS_LINES, whose order
    is its place in ps_lines.o.

    lines: the record ps_lines. name: the line's name.
    Returns the slice of lines.o."""
    offset = 0
    for line, width, way in PS_LINES:
        if way != PS_LINE_OUT:
            continue
        if line == name:
            return lines.o[offset:offset + width]
        offset += width
    raise ValueError(f"no output line {name!r}")


class ControlLines(Module):
    """Join the PS's lines, the enable bits and the band at the chip's
    control pads.

    Parameters:
        pads:   the board's pad record ad9361_rfic: rst_n, enable, txnrx,
                en_agc, sync, ctrl (4), stat (8).
        amp_en: the pad TX_AMP_EN, or None on a board without a transmit
                amplifier, which leaves it out (ARCH-129).

    Signals:
        ps_lines (layouts.ps_lines: o 9, i 8; both ways, none): the PS's
            GPIO lines 0 to 16.
        band (layouts.band, in, rfic): registers of the spectrum engine.
        enable_rx, enable_tx, enable_reset (1 each, in, sys): rfic_enable's
            fields.
        hold (1, in, sys): PowerOnHold's register.
        amp (1, in, sys): Mode's register.
        rst_n_ps (1, out, none): the PS's line 0 itself, for row 18.

    No stream, no register. Clock domain: none.
    """

    def __init__(self, pads, amp_en):
        """Builds the wiring; the parameters are the class's."""
        self.ps_lines = Record(ps_lines)
        self.band = Record(band)
        self.enable_rx = Signal()
        self.enable_tx = Signal()
        self.enable_reset = Signal()
        self.hold = Signal()
        self.amp = Signal()
        self.rst_n_ps = Signal()
        lines = self.ps_lines
        ctrl = ps_line(lines, "ctrl")

        # RESETB is low while any of the three holds the chip in reset, the
        # power-on hold among them (ARCH-095); ENABLE and TXNRX are high
        # while either asks for its chain.
        self.comb += [
            pads.rst_n.eq(ps_line(lines, "rst_n") & ~self.enable_reset & ~self.hold),
            pads.enable.eq(ps_line(lines, "enable") | self.enable_rx),
            pads.txnrx.eq(ps_line(lines, "txnrx") | self.enable_tx),
            pads.en_agc.eq(ps_line(lines, "en_agc")),
            pads.sync.eq(ps_line(lines, "sync")),
        ]

        # CTRL_IN1 to 3 carry the band while the spectrum engine drives it
        # (REQ-SPE-001); CTRL_IN0 is always the PS's.
        self.comb += [
            pads.ctrl[RFIC_BAND_CTRL].eq(Mux(self.band.drive, self.band.band,
                                             ctrl[RFIC_BAND_CTRL])),
            pads.ctrl[:RFIC_BAND_CTRL.start].eq(ctrl[:RFIC_BAND_CTRL.start]),
        ]

        # The status lines to the PS.
        self.comb += lines.i.eq(pads.stat)

        # The amplifier's pad, where the board has one (ARCH-129).
        if amp_en is not None:
            self.comb += amp_en.eq(self.amp)

        # The PS's line 0 itself, for row 18.
        self.comb += self.rst_n_ps.eq(ps_line(lines, "rst_n"))
