#
# capturestore.py: a capture asked for, and its 16 words kept for software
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
# The data port's CaptureStore: a write of rfic_capture starts a capture
# through row 20, and the 16 words that row 21 brings are kept in a memory of
# LUT RAM, which rfic_capture_word shows at rfic_capture_index. A write during
# a capture, or while the port's clock is not alive, does nothing, so row 20
# carries at most one pulse a capture, far fewer than its PulseCrossing allows.
# The words are no frames and pass no FrameMend: the store counts them, and
# ends a capture when `alive` falls. `taken` says whether the capture the last
# write asked for was taken, so that software never reads the words of the
# capture before as the answer to its write (REQ-RAD-009).
#
# A clock that stands outside a reset keeps what it had: Capture's count
# and the words in row 21 go on when it returns. So the store writes a
# word only while a capture is under way, and takes a write of
# rfic_capture only once the clock has been alive for the settle time,
# rfic_settle() clocks of sys, by which the rest of a capture the clock left
# has surely arrived: the 16 words kept are always one capture's.

from migen import If, Memory, Module, Signal
from migen.genlib.misc import WaitTimer
from litex.soc.interconnect import stream

from bitqan.rfic.layouts import RFIC_CAPTURE_WORDS, capture

# The capture index's width.
RFIC_CAPTURE_INDEX_BITS = (RFIC_CAPTURE_WORDS - 1).bit_length()


class CaptureStore(Module):
    """Ask for a capture and keep its 16 words for the register that shows
    them.

    Parameters:
        settle: the settle time in clocks of sys, rfic_settle() at the
            data port's slowest clock.

    Streams:
        sink (layouts.capture, in, sys): row 21's sys side; `ready` is the
            constant 1.

    Signals, all in sys:
        capture (1, in): the strobe of a write of rfic_capture.
        capture_index (4, in): rfic_capture_index.
        alive (1, in): from Alive.
        start (1, out): row 20's pulse; a register. It follows a write
            only while no capture is under way and the clock has been
            alive for the settle time.
        capture_word (26, out): the word at capture_index, a clock later;
            a register without a reset.
        taken (1, out): the memory holds the 16 words of the capture the
            last write in Idle asked for: rfic_capture_taken. A register,
            0 after reset.

    No register of the bus. Clock domain: sys.
    """

    def __init__(self, settle):
        """Builds the memory, its indices, the state bit and `taken`; the
        parameter is the class's."""
        self.sink = stream.Endpoint(capture)
        self.capture = Signal()
        self.capture_index = Signal(RFIC_CAPTURE_INDEX_BITS)
        self.alive = Signal()
        self.start = Signal()
        self.taken = Signal()
        word = self.sink.payload.raw_bits()
        self.capture_word = Signal(len(word), reset_less=True)

        # The clock has been alive for the settle time: the timer counts
        # while `alive` is high and is cleared when it falls.
        self.submodules.settle = settle = WaitTimer(settle)
        self.comb += settle.wait.eq(self.alive)

        # A capture is asked for while none is under way and the clock is
        # alive and has settled; the state bit holds it until its
        # sixteenth word has arrived or the clock is gone. A word is kept
        # only while it is held.
        busy = Signal()
        index = Signal(RFIC_CAPTURE_INDEX_BITS)
        asked = Signal()
        kept = Signal()
        last = Signal()
        self.comb += [
            asked.eq(~busy & self.capture & self.alive & settle.done),
            kept.eq(self.sink.valid & busy),
            last.eq(kept & (index == RFIC_CAPTURE_WORDS - 1)),
            self.sink.ready.eq(1),
        ]
        self.sync += [
            self.start.eq(asked),
            If(asked, busy.eq(1)).Elif(~self.alive | last, busy.eq(0)),
        ]

        # `taken`: every write in Idle clears it, the refused one as the
        # accepted one; the sixteenth word of a capture sets it. A write
        # in Busy changes nothing: the capture under way is the one asked
        # for.
        self.sync += If(~busy & self.capture, self.taken.eq(0)).Elif(last, self.taken.eq(1))

        # A word kept is written at the write index, which a start sets
        # to 0 and every word kept moves on; any other word is dropped.
        self.specials.memory = memory = Memory(len(word), RFIC_CAPTURE_WORDS)
        write = memory.get_port(write_capable=True)
        read = memory.get_port(async_read=True)
        self.specials += write, read
        self.comb += [
            write.adr.eq(index),
            write.dat_w.eq(word),
            write.we.eq(kept),
            read.adr.eq(self.capture_index),
        ]
        self.sync += If(asked, index.eq(0)).Elif(kept, index.eq(index + 1))

        # The word at the index, into the register that shows it.
        self.sync += self.capture_word.eq(read.dat_r)
