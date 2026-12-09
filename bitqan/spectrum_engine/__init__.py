#
# __init__.py: the spectrum engine's package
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
# The spectrum engine, which steps the radio through up to eight bands and
# sends each band's spectrum on slot 3. One module a file, each in one clock
# domain (MOD-003): the port's for the scan and the frames, sys for the banks,
# the streamer and the registers. Beside them, plain Python: format.py, the
# datagram's description; packets.py, what is computed from it; layouts.py, the
# block's layouts and constants. The arithmetic of the chain is in bitqan/dsp
# (ARCH-026).
