#
# profiles.py: the width of a band, from the chip's fast-lock profiles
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
# The width of the record `band`'s `band`, the AD9361's receive fast-lock
# profile that CTRL_IN1 to 3 select: 3 bits, eight profiles. Plain data
# that imports nothing, so that the shared constants
# (bitqan/common/shared_constants.py, ARCH-098) take a scan's eight bands
# from here, the one source of the number, without Migen; layouts.py gives
# it on to the blocks.

RFIC_BAND_BITS = 3
