#
# data.py: the register export's data files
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
# LiteX's csr.csv and csr.json: the registers, the blocks and the
# constants as data, for the JTAG tool and the tests; csr.csv with the
# export's banner.

from pathlib import Path

from litex.soc.integration.export import get_csr_csv, get_csr_json

from bitqan.common.export.rows import EXPORT_WRITTEN_LITEX
from bitqan.common.generated import rebannered

# The files, below the tree's directory.
EXPORT_CSV = Path("csr.csv")
EXPORT_JSON = Path("csr.json")


def files(soc, regions):
    """The data files: {path: text}.

    soc:     the finalised design.
    regions: per block LiteX's region made of its rows.
    """
    return {
        EXPORT_CSV: rebannered(get_csr_csv(soc, regions, soc.constants, soc.mem_regions), EXPORT_CSV.name,
                               "the registers, the blocks and the constants", "#", EXPORT_WRITTEN_LITEX),
        EXPORT_JSON: get_csr_json(soc, regions, soc.constants, soc.mem_regions),
    }
