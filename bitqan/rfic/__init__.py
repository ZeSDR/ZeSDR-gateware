#
# __init__.py: the data port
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
# The data port's block: the AD936x's data pins, its turn and pairing, the time
# base, the test of the port, the mode and the control lines; one module a
# file, each in one clock domain. layouts.py declares what the IQ stream, the
# spectrum engine, the downmixers and the board import (the sample interface,
# the records mode and band, the PS's lines) and the block's own layouts;
# sequence.py is the chip's test sequence in plain Python.
