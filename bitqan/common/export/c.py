#
# c.py: the register export's C headers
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
# The C headers of the export: LiteX's csr.h, with the field functions,
# and soc.h, the build's constants, each with the export's banner; and
# the export's own: csr_blocks.h, the blocks user space may open, and
# system.h, the header LiteX's csr.h includes.

from pathlib import Path

from litex.soc.integration.export import get_csr_header, get_soc_header

from bitqan.common.export.rows import EXPORT_PAGING, EXPORT_WRITTEN, EXPORT_WRITTEN_LITEX, node_of
from bitqan.common.generated import banner, rebannered

# The files, below the tree's directory.
EXPORT_CSR_H = Path("include", "generated", "csr.h")
EXPORT_SOC_H = Path("include", "generated", "soc.h")
EXPORT_BLOCKS_H = Path("include", "generated", "csr_blocks.h")
EXPORT_SYSTEM_H = Path("include", "system.h")


def system_h():
    """include/system.h: the header LiteX's csr.h includes, which a design
    without a processor of LiteX's has nothing to declare in."""
    return (banner("system.h", "the header LiteX's csr.h includes", EXPORT_WRITTEN +
                   " A design without a processor of LiteX's has nothing to declare here.", " *") +
            "#ifndef __GENERATED_SYSTEM_H__\n#define __GENERATED_SYSTEM_H__\n#endif\n")


def blocks_h(soc, users):
    """include/generated/csr_blocks.h: the blocks of the class user, in
    the order of their places, with their nodes; the size of a place and
    the number of places. It is included behind csr.h, whose
    CSR_BLOCK_BASE it names.

    users: the names of the blocks of the class user, in order.
    """
    places = soc.bus.regions["csr"].size // EXPORT_PAGING
    nodes = {name: f"CSR_{name.upper()}_NODE" for name in users}
    width = max(map(len, nodes.values()), default=0)
    text = banner("csr_blocks.h", "the register blocks user space may open", EXPORT_WRITTEN +
                  " Included behind csr.h, whose bases it names.", " *")
    text += ("#ifndef __GENERATED_CSR_BLOCKS_H__\n#define __GENERATED_CSR_BLOCKS_H__\n\n"
             "/* A block's place in bytes, and the places of the register space. */\n"
             f"#define CSR_BLOCK_SIZE   0x{EXPORT_PAGING:x}\n#define CSR_BLOCK_PLACES {places}\n\n"
             "/* Each block's node in the device tree, as UIO names its device. */\n")
    text += "".join(f"#define {nodes[name]:<{width}} \"{node_of(name)}\"\n" for name in users)
    text += ("\nstruct csr_block {\n"
             "\tconst char *name;   /* the block, as its registers are prefixed */\n"
             "\tconst char *node;   /* its node in the device tree, as UIO names its device */\n"
             "\tunsigned long base; /* CSR_BLOCK_BASE of csr.h */\n"
             "};\n\n"
             "/* The initialiser of the table of the blocks, in the order of their places. */\n"
             "#define CSR_USER_BLOCKS { \\\n")
    names = max((len(name) for name in users), default=0) + len('"",')
    for name in users:
        quoted, node = f'"{name}",', f"{nodes[name]},"
        text += f"\t{{ {quoted:<{names}} {node:<{width + 1}} CSR_{name.upper()}_BASE }}, \\\n"
    return text + "}\n\n#endif\n"


def files(soc, regions, users):
    """The C headers: {path: text}.

    soc:     the finalised design.
    regions: per block LiteX's region made of its rows.
    users:   the names of the blocks of the class user, in order.
    """
    return {
        EXPORT_CSR_H: rebannered(
            get_csr_header(regions, soc.constants, csr_ordering=soc.csr.ordering,
                           csr_base=soc.mem_regions["csr"].origin, with_fields_access_functions=True),
            EXPORT_CSR_H.name, "the registers' addresses and access functions", "//", EXPORT_WRITTEN_LITEX),
        EXPORT_SOC_H: rebannered(get_soc_header(soc.constants), EXPORT_SOC_H.name,
                                 "the build's constants", "//", EXPORT_WRITTEN_LITEX),
        EXPORT_SYSTEM_H: system_h(),
        EXPORT_BLOCKS_H: blocks_h(soc, users),
    }
