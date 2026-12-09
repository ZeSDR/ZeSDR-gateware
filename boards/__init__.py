#
# __init__.py: the boards, one module each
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
# The boards the design is built for, a module each (MOD-002, ARCH-125):
# what is that board's and nothing else, its pins, its part, its PS's
# settings and its facts, as its platform. What the Zynq-7000 boards share
# is the package arch.zynq7000; the blocks and their joining are the
# package bitqan's, for no board. One script, zesdr.py, builds the design
# for the board it is named, by its module's name: the name the Makefile's
# BOARD takes too. Every module here but this registry is a board: a new
# board is a new file, and the Makefile finds the boards by the same rule.

import importlib
from pathlib import Path

# The boards, each by its module's name.
BOARDS = tuple(sorted(p.stem for p in Path(__file__).parent.glob("*.py") if p.stem != "__init__"))


def platform(name):
    """A board's platform class, by the board's name.

    name: a name of BOARDS. Returns its module's Platform; a
    ModuleNotFoundError for a name no board has."""
    return importlib.import_module(f"boards.{name}").Platform
