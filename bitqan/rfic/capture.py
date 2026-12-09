#
# capture.py: 16 consecutive samples of the port taken when asked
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
# The data port's Capture: RFIC_CAPTURE_WORDS consecutive samples of port_word,
# a word a clock into row 21's StreamCrossing, for software to read through
# CaptureStore (REQ-RAD-009). The source does not look at `ready`: the crossing
# is 16 words deep and empty when a capture starts, its sys side takes a word
# in every clock, and it is in reset only while this module is too or the start
# never came; so a word it does not take cannot occur (ARCH-008).
#
# Written for sys and renamed into rfic by DataPort.

from migen import If, Module, Signal
from litex.soc.interconnect import stream

from bitqan.rfic.layouts import RFIC_CAPTURE_WORDS, capture, port_word


class Capture(Module):
    """Take 16 consecutive samples when asked.

    Streams:
        port_word (layouts.port_word, in, rfic): the sample of this clock;
            `valid` and `ready` are not used.
        source (layouts.capture, out, rfic): the samples taken, a word a
            clock, from registers; it does not look at `ready`.

    Signals:
        start (1, in, rfic): row 20's pulse; one during a capture starts
            it again.

    No register of the bus. Clock domain: rfic (written as sys).
    """

    def __init__(self):
        """Builds the counter and the source's registers."""
        self.port_word = stream.Endpoint(port_word)
        self.source = stream.Endpoint(capture)
        self.start = Signal()
        sample, word = self.port_word, self.source

        # The samples still to take: all of them after a start.
        left = Signal(max=RFIC_CAPTURE_WORDS + 1)
        self.sync += If(self.start, left.eq(RFIC_CAPTURE_WORDS)).Elif(left != 0, left.eq(left - 1))

        # The sample of every clock with samples left, into the source.
        self.sync += [
            word.valid.eq(left != 0),
            If(left != 0,
                word.q.eq(sample.q),
                word.i.eq(sample.i),
                word.ch.eq(sample.ch),
                word.frame_bad.eq(sample.frame_bad),
            ),
        ]
