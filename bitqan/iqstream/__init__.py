#
# __init__.py: the IQ stream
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
# The IQ stream's block: the radio's samples to and from packets on slot 1,
# every packet timed. One module a file, each in one clock domain (MOD-003):
# the cutter and the player in the port's clock, the others in sys; iqstream.py
# is the block's top and holds the crossings. format.py describes the three
# formats as plain data, packets.py computes from them, layouts.py declares the
# block's own streams.
