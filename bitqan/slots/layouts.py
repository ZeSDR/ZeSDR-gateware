#
# layouts.py: the slot interface's layouts and the block's own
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
# Declared once (IF-001, ARCH-018). The slot interface's four, slot_tx,
# slot_rx, slot_status and slot_status_rfic, are the system's and
# are what the users outside the block import; the others, slots_*, are
# the block's own. Bytes lie in words as in bitqan/net's frame: byte k in
# word k / 4, lane k mod 4, only a last word partly valid.
#
# Every stream here is whole: a payload or a frame comes without a gap,
# `valid` high from its first word to its last, and its facts are valid
# with every word and are read with its first word alone. A payload has at
# least one byte. `length` is in bytes: of the frame in slots_claimed, of
# the payload everywhere else. slots_ticket is one word a ticket. `first`
# is never driven or read.
#
# A record is a layout of levels, each a register's output in sys, but for
# max_payload and local_mac, one level of logic behind registers
# (SlotRegisters), and slot_status_rfic, a crossing's output in the port's
# clock. A slot's settings in a record are its committed set
# (REG-003), never the registers as written. A per-slot part of a record
# is named slot_<n>.

from migen import C, Cat

from litex.soc.interconnect.stream import EndpointDescription

from bitqan.net.frame import (NET_CHECKSUM_BITS, NET_DATA_BITS, NET_IP_BITS, NET_LENGTH_BITS,
                              NET_MAC_BITS, NET_PORT_BITS, NET_SLOT_BITS, NET_SLOT_COUNT,
                              NET_WORD_SIZE, slot_name)
from bitqan.slots.headers import slot_header
from bitqan.slots.packets import NET_TEST_NUMBER_BITS
from bitqan.slots.roles import SLOT_SENDERS

# The words of a payload of up to 9 000 bytes, as the trim, the test
# source and the test check count them.
SLOT_PLACE_BITS = 12

# A payload's words: four bytes and a bit per valid byte.
_WORDS = [("data", NET_DATA_BITS), ("be", NET_WORD_SIZE)]

# slot_tx: a payload to send, from a user to its slot. `sum` is the
# one's-complement sum of its 16-bit words in network order.
slot_tx = EndpointDescription(_WORDS, [("length", NET_LENGTH_BITS), ("sum", NET_CHECKSUM_BITS)])

# slot_rx: a payload received, from a slot to its user.
slot_rx = EndpointDescription(_WORDS, [("length", NET_LENGTH_BITS)])

# slot_status: the slot's state, to a sending slot's user. `set`: the
# slot can send; `max_payload`: the largest payload in bytes it sends now.
slot_status = [("set", 1), ("max_payload", NET_LENGTH_BITS)]

# slot_status_rfic: a radio slot's state in the port's clock, to its user
# of the samples (ARCH-122). `set`: slot_status' `set`, a cleared one held
# low by an OffHold, crossed by UdpSlots.
slot_status_rfic = [("set", 1)]

# slots_claimed: a frame claimed for a slot, as the receive store gives it.
slots_claimed = EndpointDescription(_WORDS, [("length", NET_LENGTH_BITS),
                                             ("slot", NET_SLOT_BITS)])

# slots_payload: a received payload with the unwrap's verdict: `sound`, it
# fits its frame and the slot; `known`, it is from the slot's remote;
# `last_word`, the number of the word that holds its last byte, made with
# the verdict so that the trim compares a register with its count
# (ARCH-062).
slots_payload = EndpointDescription(_WORDS, [("length", NET_LENGTH_BITS),
                                             ("slot", NET_SLOT_BITS),
                                             ("sound", 1), ("known", 1),
                                             ("last_word", SLOT_PLACE_BITS)])

# slots_collected: a payload to send, as the round robin passes it on,
# with the slot it is from.
slots_collected = EndpointDescription(_WORDS, [("length", NET_LENGTH_BITS),
                                               ("sum", NET_CHECKSUM_BITS),
                                               ("slot", NET_SLOT_BITS)])

# slots_headed: a payload with its frame's 42 bytes of headers as facts,
# named as the joined header names them.
slots_headed = EndpointDescription(_WORDS, slot_header.get_layout())

# slots_framed: a whole frame, headers and payload, without facts.
slots_framed = EndpointDescription(_WORDS)

# slots_ticket: a test payload owed, as its number.
slots_ticket = EndpointDescription([("number", NET_TEST_NUMBER_BITS)])

# slots_values_rx, to the unwrap: per slot its remote and its largest
# payload.
slots_values_rx = [(slot_name(n), [("remote_ip", NET_IP_BITS),
                                  ("remote_port", NET_PORT_BITS),
                                  ("max_payload", NET_LENGTH_BITS)])
                   for n in range(NET_SLOT_COUNT)]

# slots_values_tx, to the wrap: per sending slot its port, its remote,
# which side it is bound to (`local`: Linux), whether it is set and its
# largest payload; once, the board's MAC and address and the slots' MAC
# on the on-board link.
slots_values_tx = [(slot_name(n), [("port", NET_PORT_BITS),
                                  ("remote_mac", NET_MAC_BITS),
                                  ("remote_ip", NET_IP_BITS),
                                  ("remote_port", NET_PORT_BITS),
                                  ("local", 1),
                                  ("set", 1),
                                  ("max_payload", NET_LENGTH_BITS)])
                   for n in SLOT_SENDERS] + [
    ("mac", NET_MAC_BITS),
    ("ip", NET_IP_BITS),
    ("local_mac", NET_MAC_BITS),
]

# A slot's eight counts in the block's CounterBank, by their number in the
# slot: count k of slot n is the bank's count 8 n + k, at word 16 n + 8 + k
# of the block `slot`. Every module that moves one names it here.
SLOT_RX_FRAMES = 0          # A payload delivered.
SLOT_RX_BYTES = 1           # Its bytes.
SLOT_RX_FILTERED = 2        # A sound frame not from the slot's remote.
SLOT_RX_DROPPED = 3         # No room in the store, or not sound.
SLOT_TX_FRAMES = 4          # A frame sent.
SLOT_TX_BYTES = 5           # Its payload's bytes.
SLOT_TX_DROPPED = 6         # A payload refused or lost inside the block.
SLOT_RX_CHECKSUM = 7        # A wrong IPv4 header or UDP checksum.
SLOT_COUNTS = ("rx_frames", "rx_bytes", "rx_filtered", "rx_dropped", "tx_frames",
               "tx_bytes", "tx_dropped", "rx_checksum")

# The bits of a count's number in a slot, and of the bank's index.
SLOT_COUNT_BITS = 3
SLOT_INDEX_BITS = SLOT_COUNT_BITS + NET_SLOT_BITS

# An event of the bank, `index` the count it moves and `amount` what it
# adds: 1 bit for an input that counts, 16 for one that adds bytes or a
# number of payloads (the library's CounterBank). It never waits and
# comes from registers.
SLOT_AMOUNT_BITS = 16

# The fewest clocks between two events of one input of the slots'
# CounterBank: the fewest any input keeps, the Wrap's seven, and not below
# its six inputs (registers.py, SLOT_EVENT_INPUTS).
SLOT_EVENT_SPACING = 7

# The test stream's period and count, in clocks and in payloads.
SLOT_TEST_SETTING_BITS = 32
slots_event = EndpointDescription([("index", SLOT_INDEX_BITS), ("amount", 1)])
slots_event_sum = EndpointDescription([("index", SLOT_INDEX_BITS),
                                       ("amount", SLOT_AMOUNT_BITS)])


def event_index(slot, count):
    """The bank's index of a slot's count, as logic.

    slot:  the slot's number, a Migen value of NET_SLOT_BITS.
    count: the count's number in the slot, an int (SLOT_RX_FRAMES ...).
    Returns the index, 8 slot + count, an expression of SLOT_INDEX_BITS."""
    return Cat(C(count, SLOT_COUNT_BITS), slot)
