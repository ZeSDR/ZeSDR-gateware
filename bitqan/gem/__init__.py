#
# __init__.py: Linux's MAC and DMA, the network card the macb driver sees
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
# The block Linux's MAC and DMA, one module a file, all in sys. layouts.py
# declares the block's own streams, records and constants; format.py describes
# the two descriptors of GEM's rings. The package imports bitqan.net and the
# library; nothing of the network path imports it (ARCH-080). A module imports
# the layouts as a name space: from bitqan.gem import layouts as gem, then
# gem.run, gem.rx_control.
