#
# registers.py: Registers, the downmixers' register block dmx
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
# The register block `dmx`: the block's own registers from word 0, downmixer
# n's behind them, 4 words each, a power of two: its three registers and a free
# word (SCOPE-003). Every register has its place:
#
#   0      dmx_frames                 status, 12 bits: word.frames
#   1      dmx_packets                status, 32 bits: packets kept
#   2      dmx_dropped                status, 32 bits: packets not handed
#                                     over
#   3      dmx_apply                  strobe, a bit a downmixer
#   4+4n   dmx_mixer<n>_decimation    storage, 6 bits
#   5+4n   dmx_mixer<n>_frequency     storage, 10 bits
#   6+4n   dmx_mixer<n>_channel       storage, 1 bit
#   7+4n   free                       the library's CSRGap
#
# The three settings of a downmixer are written at any time and take
# effect together with its bit of dmx_apply (REG-003, ARCH-077,
# ARCH-056); they read back as written. The number of downmixers is the
# format's alone (ARCH-081): the block declares no build constant. The
# block's two counts are kept here, from the Sender's pulses, in an
# EventCounter of sys (ARCH-074: fewer than eight).

from migen import Cat, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRConstant, CSRStatus

from bitqan.common.event_counter import EVENT_COUNT_BITS, EventCounter
from bitqan.common.raw_csr import RawCSR
from bitqan.downmix import layouts, packets
from bitqan.downmix.mixerregisters import MixerRegisters

# The places of the block's own registers; the downmixers' follow them
# (mixerregisters.py).
DMX_FRAMES_PLACE = 0
DMX_PACKETS_PLACE = 1
DMX_DROPPED_PLACE = 2
DMX_APPLY_PLACE = 3

# The two counts: payloads kept, from one pulse; packets not handed over,
# from two, the gate's and the queue's drops, which count two in one
# clock.
DMX_KEPT_EVENT = 0
DMX_DROPPED_EVENT = 1
DMX_PULSES = (1, 2)


class Registers(LiteXModule):
    """The register block `dmx`.

    Signals, all in sys:
      mixers[n] (out): downmixer n's MixerRegisters, whose storages
              decimation.storage, frequency.storage and channel.storage
              are its three registers.
      apply (out, a bit a downmixer): bit n high for the one clock after
              a write of dmx_apply with bit n set: the commit of
              downmixer n's SettingLatch; a register (REG-002).
      frames (in, 12 bits): Settings' word.frames, shown in dmx_frames.
      kept, gate_dropped, queue_dropped (in): the Sender's pulses, one
              clock each, counted into dmx_packets and dmx_dropped.
    Registers: those of the table above.
    Clock domains: sys.
    """

    def __init__(self):
        """Builds the registers and their places."""
        count = packets.DOWNMIXERS
        self.frames = Signal(layouts.DMX_COUNT_BITS)
        self.kept = Signal()
        self.gate_dropped = Signal()
        self.queue_dropped = Signal()

        # The block's own registers.
        self._frames = CSRStatus(layouts.DMX_COUNT_BITS, n=DMX_FRAMES_PLACE, name="frames",
                                 description="Frames a packet holds with the settings as "
                                             "applied by software; 0: none is sent.")
        self._packets = CSRStatus(EVENT_COUNT_BITS, n=DMX_PACKETS_PLACE, name="packets",
                                  description="Packets stored whole for slot 2. Wraps.")
        self._dropped = CSRStatus(EVENT_COUNT_BITS, n=DMX_DROPPED_PLACE, name="dropped",
                                  description="Packets begun and not handed over. Wraps.")
        self._apply = RawCSR(count, "apply", "Bit n: apply downmixer n's decimation, "
                             "frequency and channel as they are written now. Reads 0.",
                             "strobe", n=DMX_APPLY_PLACE)

        # The downmixers' banks, as a build constant: DMX_COUNT, the length
        # of the software's array of them (ARCH-043), as SLOT_COUNT is the
        # slots'.
        self.count = CSRConstant(count, name="count")
        self.comb += self._frames.status.eq(self.frames)

        # The counts: payloads kept; packets dropped by the gate or the
        # queue. The two can pulse in one clock, the queue's for a packet
        # that passed the gate a few clocks before, and then count two.
        self.counter = counter = EventCounter(events=DMX_PULSES)
        self.comb += [
            counter.event.eq(Cat(self.kept, self.gate_dropped, self.queue_dropped)),
            self._packets.status.eq(counter.count[DMX_KEPT_EVENT]),
            self._dropped.status.eq(counter.count[DMX_DROPPED_EVENT]),
        ]

        # The downmixers' registers, a bank each, added under the name
        # mixer<n>, which names its registers (dmx_mixer<n>_*), and handed
        # on as a list; dmx_apply's strobe as it is, bit n downmixer n's
        # (ARCH-056).
        self.mixers = []
        for n in range(count):
            mixer = MixerRegisters(n)
            setattr(self, f"mixer{n}", mixer)
            self.mixers.append(mixer)
        self.apply = self._apply.strobe
