#
# __init__.py: signal processing in the gateware: the FFT and its stages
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
# The spectrum engine's arithmetic (ARCH-026): fixed.py, the fixed-point
# arithmetic and a bit-exact model of it; pipeline.py, what every stage of the
# chain shares (its layouts, the stage rule's delayed()); window.py, the
# window; butterfly.py and twiddle.py, the FFT's two kinds of stage, and
# fft.py, the stages in the model's order; power.py, |X|^2 of each bin;
# logpower.py and magnitude.py, a bin's value in the log and the linear scale,
# and value.py, the one scale in use. Each stage is written for one clock and
# renamed into the port's where it is used.
