#
# station.py: StationFilter, what Linux's driver asked to receive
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
# The shared path's station filter: it watches a frame from the wire and says
# whether its destination address is one Linux's driver asked to receive
# (REQ-NET-007). It reads bytes 0 to 5: word 0 registers what the first four
# bytes say, word 1 what the last two complete and the hash filter's row that
# the index names, and the clock after word 1 the answer, the row's bit
# selected from registers. It watches the stage in front of the light modules',
# so that its answer holds when theirs do. The hash is the GEM's: bit n of the
# six-bit index is the exclusive or of the address's bits n, n + 6, ..., n +
# 42, bit 0 the lowest bit of byte 0, so the address's bits are the stream's:
# word 0's 32, then the lower half of word 1.

from functools import reduce
from operator import and_, xor

from migen import Array, Cat, If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net import frame as net
from bitqan.net import layouts as shared
from bitqan.net.frame import address_byte, byte_is, byte_there

# The destination address: 6 bytes, the first four in word 0, the last
# two in lanes 0 and 1 of word 1.
NET_STATION_HEAD_SIZE = net.NET_WORD_SIZE

# The GEM's hash: an index of 6 bits into a filter of 64, seen as rows of
# 16 bits: the index's top two bits select a row with word 1, its lower
# four the bit in the clock after.
NET_STATION_HASH_INDEX_BITS = 6
NET_STATION_HASH_COLUMN_BITS = 4
NET_STATION_HASH_ROW_SIZE = 1 << NET_STATION_HASH_COLUMN_BITS
NET_STATION_BROADCAST_BYTE = 0xff


def hash_part(bits, first):
    """The GEM's hash over a run of the address's bits.

    bits:  the run, a Migen value; bit i of it is the address's bit
           `first` + i.
    first: the place in the address of the run's first bit.
    Returns the six bits of the index that the run contributes, a list of
    one-bit expressions, bit n first."""
    index = []
    for n in range(NET_STATION_HASH_INDEX_BITS):
        taken = [bits[place - first] for place in range(n, net.NET_MAC_BITS,
                                                         NET_STATION_HASH_INDEX_BITS)
                 if first <= place < first + len(bits)]
        index.append(reduce(xor, taken))
    return index


class StationFilter(LiteXModule):
    """Says whether a frame's destination address is one Linux's driver
    asked to receive.

    Streams:  `watch`, of `shared.watch`: the frame's words, each a register's
              output, a clock ahead of the light modules'; never waits
              (`ready` is the constant 1).
    Signals:  in, each a register of its owner:
              `mac`, `mac_set`  Linux's MAC address and that it is not 0,
                                `Registers'`; compared in the clock a word
                                is watched.
              `copy_all`, `no_broadcast`, `multicast_hash`,
              `unicast_hash`  what the driver set, `station`'s; compared
                              in the clock word 1 is watched.
              `hash`  the hash filter, `station`'s; compared in the clock
                      word 1 is watched.
              out, a register:
              `asked`  the frame is asked for; it holds from the second
                       clock after the frame's last word is watched until
                       the clock after the next frame's first word is
                       watched, that clock included.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the filter; it has no parameter."""
        self.watch = stream.Endpoint(shared.watch)
        self.mac = Signal(net.NET_MAC_BITS)
        self.mac_set = Signal()
        self.copy_all = Signal()
        self.no_broadcast = Signal()
        self.multicast_hash = Signal()
        self.unicast_hash = Signal()
        self.hash = Signal(net.NET_HASH_BITS)
        # RST-001: a datapath register, set by every frame's words.
        self.asked = Signal(reset_less=True)
        watch = self.watch
        self.comb += watch.ready.eq(1)

        # Word 0: whether bytes 0 to 3 are the station's, all ones; the
        # group bit; the hash of the address's first 32 bits; that `asked`
        # is cleared in the clock after. RST-001: datapath registers,
        # loaded with word 0 before they are read.
        head = Signal(reset_less=True)
        ones = Signal(reset_less=True)
        group = Signal(reset_less=True)
        early = Signal(NET_STATION_HASH_INDEX_BITS, reset_less=True)
        clear = Signal()
        head_bytes = range(NET_STATION_HEAD_SIZE)
        self.sync += [
            clear.eq(watch.valid & (watch.index == 0)),
            If(watch.valid & (watch.index == 0),
                head.eq(reduce(and_,
                               [byte_is(watch, k, address_byte(self.mac, k)) for k in head_bytes])),
                ones.eq(reduce(and_,
                               [byte_is(watch, k, NET_STATION_BROADCAST_BYTE) for k in head_bytes])),
                group.eq(watch.data[0] & byte_there(watch, 0)),
                early.eq(Cat(*hash_part(watch.data, 0))),
            ),
        ]

        # Word 1: the last two bytes complete each case of the filter,
        # into registers: `direct`, the cases the hash plays no part
        # in; `by_hash`, whether the filter's bit decides; the filter's row
        # that the hash's index names, and the bit's place in it; and that
        # `asked` is decided in the clock after. A frame that ends before
        # byte 5 is asked for by none (REQ-NET-007).
        tail = range(NET_STATION_HEAD_SIZE, net.NET_MAC_SIZE)
        late = hash_part(watch.data[:16], net.NET_DATA_BITS)
        own = head & reduce(and_, [byte_is(watch, k, address_byte(self.mac, k))
                                                 for k in tail])
        broadcast = ones & reduce(and_,
                                  [byte_is(watch, k, NET_STATION_BROADCAST_BYTE) for k in tail])
        there = byte_there(watch, tail[0]) & byte_there(watch, tail[-1])
        index = Cat(*[early[n] ^ late[n] for n in range(NET_STATION_HASH_INDEX_BITS)])
        rows = Array(self.hash[at:at + NET_STATION_HASH_ROW_SIZE]
                     for at in range(0, net.NET_HASH_BITS, NET_STATION_HASH_ROW_SIZE))
        direct = Signal(reset_less=True)
        by_hash = Signal(reset_less=True)
        row = Signal(NET_STATION_HASH_ROW_SIZE, reset_less=True)
        column = Signal(NET_STATION_HASH_COLUMN_BITS, reset_less=True)
        decide = Signal()
        self.sync += [
            decide.eq(watch.valid & (watch.index == 1)),
            If(watch.valid & (watch.index == 1),
                direct.eq(there & (
                    self.copy_all |
                    ~self.mac_set |
                    own |
                    broadcast & ~self.no_broadcast)),
                by_hash.eq(there & (
                    group & ~broadcast & self.multicast_hash |
                    ~group & self.unicast_hash)),
                row.eq(rows[index[NET_STATION_HASH_COLUMN_BITS:]]),
                column.eq(index[:NET_STATION_HASH_COLUMN_BITS]),
            ),
        ]

        # The clock after word 0 clears `asked`; the clock after word 1
        # sets it, the row's bit selected by the registered place
        # (ARCH-062).
        hashed = Array(row[n] for n in range(NET_STATION_HASH_ROW_SIZE))[column]
        self.sync += If(clear,
            self.asked.eq(0),
        ).Elif(decide,
            self.asked.eq(direct | by_hash & hashed),
        )
