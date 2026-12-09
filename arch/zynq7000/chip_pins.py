#
# chip_pins.py: the AD9361's resources, made from a board's balls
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
# The AD9361's two resources, ad9361_rfic and ad9361_spi, written once for
# every board (ARCH-127): a board names its balls, and these give the
# subsignals, their names and their I/O standards (ARCH-128). The data
# port is LVDS (ARCH-132): its 16 pairs are LVDS_25, the inputs with
# DIFF_TERM, a pair's two pins named _p and _n; the control lines and the
# SPI are LVCMOS25, as they share the pairs' bank or one declared alike. A
# pin of a bus that lies in a bank of another voltage keeps that bank's
# standard through its board's PIN_STANDARDS (platform.py).
#
# A pair is given as "P N", its two balls; a bus of pairs as their list,
# bit 0 first; a bus of single pins as LiteX's Pins take it, bit 0 first.

from litex.build.generic_platform import IOStandard, Misc, Pins, Subsignal

# The I/O standards: the pairs', and the single-ended pins' beside them.
CHIP_PAIR_STANDARD = "LVDS_25"
CHIP_SINGLE_STANDARD = "LVCMOS25"

# The port's pairs: their names, and whether they come in (terminated
# inside, DIFF_TERM) or go out.
CHIP_PAIRS_IN = ("rx_clk", "rx_frame", "rx_data")
CHIP_PAIRS_OUT = ("tx_clk", "tx_frame", "tx_data")

# The control lines, in the order a board names them.
CHIP_CONTROL = ("rst_n", "enable", "txnrx", "en_agc", "sync", "ctrl", "stat")


def pair_subsignals(name, pairs, terminated):
    """A pair or a bus of pairs as its two subsignals, name_p and name_n.

    name: the subsignal's name without its half. pairs: "P N", or a list
    of them, bit 0 first. terminated: whether the input is terminated
    inside (DIFF_TERM). Returns the two Subsignals."""
    balls = [pairs] if isinstance(pairs, str) else list(pairs)
    p, n = zip(*(pair.split() for pair in balls))
    misc = [Misc("DIFF_TERM=TRUE")] if terminated else []
    return [Subsignal(f"{name}_{half}", Pins(" ".join(side)), IOStandard(CHIP_PAIR_STANDARD), *misc)
            for half, side in (("p", p), ("n", n))]


def ad9361_rfic(**balls):
    """The resource ad9361_rfic: the data port's 16 pairs and the chip's
    control lines.

    balls: by name, each pair or bus of pairs of CHIP_PAIRS_IN and
    CHIP_PAIRS_OUT ("P N", or the list of them), and each control line of
    CHIP_CONTROL (its balls as LiteX's Pins take them). Returns the
    resource, as a board's IO lists it; raises ValueError for a line
    missing or one the chip does not have."""
    # Every line of the chip's, and no other.
    lines = CHIP_PAIRS_IN + CHIP_PAIRS_OUT + CHIP_CONTROL
    missing, unknown = set(lines) - set(balls), set(balls) - set(lines)
    if missing or unknown:
        raise ValueError(f"ad9361_rfic: lines missing {sorted(missing)}, "
                         f"lines unknown {sorted(unknown)}")

    # The pairs, then the control lines.
    subsignals = []
    for name in CHIP_PAIRS_IN + CHIP_PAIRS_OUT:
        subsignals += pair_subsignals(name, balls[name], name in CHIP_PAIRS_IN)
    subsignals += [Subsignal(name, Pins(balls[name]), IOStandard(CHIP_SINGLE_STANDARD))
                   for name in CHIP_CONTROL]
    return ("ad9361_rfic", 0, *subsignals)


def ad9361_spi(clk, cs_n, mosi, miso):
    """The resource ad9361_spi: the chip's SPI, its select pulled up so
    that the chip is not selected while nothing drives it.

    clk, cs_n, mosi, miso: each line's ball. Returns the resource."""
    return ("ad9361_spi", 0,
            Subsignal("clk", Pins(clk)),
            Subsignal("cs_n", Pins(cs_n), Misc("PULLUP=TRUE")),
            Subsignal("mosi", Pins(mosi)),
            Subsignal("miso", Pins(miso)),
            IOStandard(CHIP_SINGLE_STANDARD))
