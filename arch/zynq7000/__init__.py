#
# __init__.py: what the Zynq-7000 boards share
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
# What every Zynq-7000 board of the design shares (MOD-002, ARCH-127): the
# base of a board's platform with its pin groups' machinery
# (platform.py), the pin groups of the chips the boards carry
# (pin_groups.py), the PS with the design's own settings (ps7.py), the
# clocks (clocks.py) and Board, which joins them and fills the board's
# interface (board.py). A board's own module, boards/<board>.py, holds its
# facts alone: its part, its pins, its pin groups and its PS's settings.
