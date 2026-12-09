#
# banks.py: Banks, a spectrum whole in a bank, handed over or skipped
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
# The banks of the spectrum engine (REQ-SPE-002): two banks of M bins in one
# memory of sys, the upper bit of its address. One is written; the other is
# free or handed over to the streamer. Behind the FrameMend every frame begins
# with `begin` and ends with `last`, with `error` once if it lost words; so a
# frame is judged by its last word alone. A whole frame is handed over when no
# spectrum is, or when the one that is is taken in that clock: the banks swap.
# Otherwise it is skipped, and the same bank is written again.
#
# A bin of the FFT's position p is written at p with its bits reversed and
# its highest bit inverted: the centred bin, the one place where the
# gateware turns the bit reversal back. The read side reads a run of the
# handed-over bank through the address, the memory's read and its output
# register, which move only while the full register stage behind them takes
# a word or is empty.

from migen import Cat, If, Memory, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import pipeline
from bitqan.spectrum_engine import layouts


def centred(place, n):
    """The centred bin of FFT position `place`, n bits: `place`'s bits
    reversed, the highest inverted, as wiring. Returns the expression."""
    return Cat(*[place[k] for k in reversed(range(1, n))], ~place[0])


class Banks(LiteXModule):
    """Two banks of a spectrum each, written by the bins and read by runs.

    Streams:  `sink`, spectrum_engine.bins(n): from the FrameMend, its
              `ready` the constant 1; `frame`, spectrum_engine.frame(n):
              a spectrum handed over, held until the streamer is done;
              `read`, spectrum_engine.read(n): a run of bins of the
              handed-over bank, held while a run is under way; `block`,
              spectrum_engine.block: the run's bins in rising order, the
              full register stage, may be held at any word.
    Signals:  `skipped`, `cut` (out): one clock high per frame skipped
              and per frame cut; registers. `lost` (out): one clock high
              per frame that could not start in Collect, its one word of
              `begin`, `last` and `error`; a register.
    Registers: none of the bus.
    Clock domains: one, `sys`.

    n: the FFT's size as a power of two.
    """

    def __init__(self, n):
        """Builds the banks; the argument is the class's."""
        size = 2**n
        self.sink = sink = stream.Endpoint(layouts.bins(n))
        self.frame = frame = stream.Endpoint(layouts.frame(n))
        self.read = read = stream.Endpoint(layouts.read(n))
        self.block = stream.Endpoint(layouts.block)
        self.skipped = Signal()
        self.cut = Signal()
        self.lost = Signal()
        self.comb += sink.ready.eq(1)
        self.memory = Memory(len(sink.value), 2 * size)
        self.specials += self.memory

        # The write side: the bank written and the next bin's place.
        written = Signal(reset_less=True)
        count = Signal(n, reset_less=True)
        place = Signal(n)
        self.comb += place.eq(Mux(sink.begin, 0, count))
        write = self.memory.get_port(write_capable=True, read_capable=False)
        self.specials += write
        self.comb += [
            write.adr.eq(Cat(centred(place, n), written)),
            write.we.eq(sink.valid),
            write.dat_w.eq(sink.value),
        ]
        self.sync += If(sink.valid, count.eq(place + 1))

        # A frame's last word: cut, or whole and handed over (the banks
        # swap, the facts of its last word to `frame`) or skipped.
        whole = sink.valid & sink.last & ~sink.error
        swap = whole & (~frame.valid | frame.ready)
        self.sync += [
            self.cut.eq(sink.valid & sink.last & sink.error & ~sink.begin),
            self.lost.eq(sink.valid & sink.last & sink.error & sink.begin),
            self.skipped.eq(whole & ~swap),
            If(swap,
                written.eq(~written),
                frame.valid.eq(1),
                frame.param.eq(sink.param),
            ).Elif(frame.ready, frame.valid.eq(0)),
        ]

        # The read side: the run's address and the bins left, from a word
        # of `read` taken while no run is under way.
        self.stage = stream.Buffer(layouts.block, pipe_valid=True, pipe_ready=True)
        self.comb += self.stage.source.connect(self.block)
        address = Signal(n, reset_less=True)
        left = Signal(n + 1, reset_less=True)
        busy = Signal()
        move = self.stage.sink.ready
        issue = move & busy
        self.comb += read.ready.eq(~busy)
        self.sync += If(read.valid & ~busy,
            address.eq(read.start), left.eq(read.count), busy.eq(read.count != 0),
        ).Elif(issue,
            address.eq(address + 1), left.eq(left - 1), busy.eq(left != 1),
        )

        # The memory's read of the handed-over bank, and its output
        # register, moving with the stage behind them.
        valid_read, last_read = Signal(), Signal(reset_less=True)
        valid_out, last_out = Signal(), Signal(reset_less=True)
        value_out = pipeline.registered_read(self, self.memory, Cat(address, ~written), issue,
                                             move & valid_read)
        self.sync += If(move,
            valid_read.eq(issue), last_read.eq(left == 1),
            valid_out.eq(valid_read), last_out.eq(last_read),
        )
        self.comb += [
            self.stage.sink.valid.eq(valid_out),
            self.stage.sink.last.eq(last_out),
            self.stage.sink.value.eq(value_out),
        ]
