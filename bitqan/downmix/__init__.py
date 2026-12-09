#
# __init__.py: the downmixers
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
# The downmixers' block, dmx: four narrow bands out of the received one, each
# mixed to 0 Hz and decimated, all in one stream of packets on slot 2. Plain
# Python: format.py, the packet's description; packets.py, what is computed
# from it; model.py, the arithmetic value for value; layouts.py, the block's
# own streams and records. One module a file, each in one clock domain:
# table.py, the oscillator's table; downmixer.py, one downmixer; start.py, what
# the downmixers do instant by instant; framer.py, the samples as packets of
# whole frames (all in the port's clock); settings.py, the committed settings
# as one word; registers.py, the register block dmx; sender.py, each packet as
# a payload of slot 2 (all in sys); downmix.py, the block: its modules joined
# and its two crossings.
