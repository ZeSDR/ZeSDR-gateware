#
# fft.py: FFT, the butterflies and multipliers in the model's order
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
# The FFT of the spectrum engine (REQ-SPE-001): a radix-2^2 single-path delay
# feedback pipeline, decimation in frequency, one element in and one out per
# position. fixed.stages() gives the order and fixed.widths() the widths, and
# the module builds exactly that list: N Butterfly and, between pairs of them,
# a Twiddle. A frame enters with its positions 0 to M - 1 and leaves with them
# in turn, M - 1 positions and the stages' latency later; position p holds the
# bin of p's bits reversed. It has no logic of its own: its boundaries are its
# first and its last stage's.

from litex.gen import LiteXModule

from bitqan.dsp import fixed
from bitqan.dsp.butterfly import BUTTERFLY_LATENCY, Butterfly
from bitqan.dsp.twiddle import TWIDDLE_LATENCY, Twiddle


def fft_latency(n):
    """The pipeline's latency at 2^n points, in elements: its stages'
    latencies, as fixed.stages() lists them."""
    return sum(BUTTERFLY_LATENCY if stage[0] == "bf" else TWIDDLE_LATENCY
               for stage in fixed.stages(n))


class FFT(LiteXModule):
    """The whole pipeline of 2^n points.

    Streams:  `sink`, dsp.element(n, fixed.IN_BITS): the windowed frames
              back to back; `source`, dsp.element(n, fixed.output_bits(n)):
              their bins in bit-reversed order, fft_latency(n) elements
              and M - 1 positions later. Neither waits.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.
    Members:  `stages`, the stages in their order.

    n: the FFT's size as a power of two, fixed.N_MIN to fixed.N_MAX.
    """

    def __init__(self, n):
        """Builds the pipeline; the argument is the class's. Raises
        ValueError for an n outside fixed.N_MIN to fixed.N_MAX."""
        # The stages of the model, in its order, at its widths.
        self.stages = []
        widths = iter(fixed.widths(n))
        bits = fixed.IN_BITS
        for stage in fixed.stages(n):
            if stage[0] == "bf":
                bits_in, bits, halve = next(widths)
                self.stages.append(Butterfly(n, stage[1], stage[2], bits_in, bits, halve))
            else:
                self.stages.append(Twiddle(n, stage[1], bits))
        self.submodules += self.stages

        # Each stage's source into the next one's sink.
        for before, after in zip(self.stages, self.stages[1:]):
            self.comb += before.source.connect(after.sink)
        self.sink = self.stages[0].sink
        self.source = self.stages[-1].source
