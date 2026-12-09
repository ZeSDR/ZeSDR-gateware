#
# ready_first_stage.py: ReadyFirstStage, a full register stage whose two
#   ends are registers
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
# The library's ReadyFirstStage: a full register stage of upstream's two
# halves in the order that puts a register at both ends, stream.PipeReady at
# the sink and stream.PipeValid at the source (IF-002, ARCH-062): `source`'s
# word and `valid` are PipeValid's registers and `sink.ready` is PipeReady's
# register.

from migen import Module
from litex.soc.interconnect import stream


class ReadyFirstStage(Module):
    """A full register stage whose two ends are registers.

    layout: the stream's EndpointDescription.
    Streams: `sink` and `source`, both of `layout`; `source`'s `valid`,
             `last`, payload and parameters are registers' outputs and so
             is `sink.ready`. One clock of latency, a word every clock,
             two words held.
    The halves: `backward`, the PipeReady at the sink, and `forward`, the
    PipeValid at the source; between them `forward.sink`, the word that
    enters the forward register, for a user that watches it arrive.
    Registers: none of software's. Clock domain: one, `sys` or as renamed.
    """

    def __init__(self, layout):
        """Builds the two halves and joins them; the argument is the
        class's."""
        self.submodules.backward = stream.PipeReady(layout)
        self.submodules.forward = stream.PipeValid(layout)
        self.sink = self.backward.sink
        self.source = self.forward.source
        self.comb += self.backward.source.connect(self.forward.sink)
