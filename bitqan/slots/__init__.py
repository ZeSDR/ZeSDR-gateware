#
# __init__.py: the UDP slots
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
# The UDP slots' block, one module a file, all in sys but the three radio
# slots' crossed `set`s, which udp_slots.py takes into the port's clock
# (ARCH-122). roles.py names the slots' users, layouts.py declares the slot
# interface and the block's own streams, records and counts, headers.py joins
# LiteEth's three headers into a slot's frame, format.py describes the test
# payload as the Format net_test, packets.py makes and reads one in plain
# Python, pattern.py makes its words as logic. The modules: registers.py
# (SlotRegisters, the block slot), receive_store.py, unwrap.py, wrap.py,
# loss_report.py, off_hold.py (OffHold, a radio slot's `set` held low after it
# falls), test_source.py, test_check.py and teststream.py (TestStream, the
# block net_test); udp_slots.py joins them into the block. The users outside
# the block (the IQ stream, the spectrum engine, the downmixers) import the
# roles and the slot interface's layouts; this package imports bitqan.net and
# none of the blocks that use it.
