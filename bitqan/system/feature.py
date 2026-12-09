#
# feature.py: the register block `feature`, what the build has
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
# The top level's FeatureRegisters: read-only, two registers whose values are
# constants of the build, for software to read first (ARCH-131).
# feature_present is FEATURE_PRESENT_BITS wide, with a field of one bit per
# feature, named as it, at its bit, in every build: a feature left out reads 0
# there, as a retired bit and every bit above the last feature's do
# (features.FEATURE_RETIRED).

from litex.gen import LiteXModule
from litex.soc.interconnect.csr import (CSRAccess, CSRConstant, CSRField, CSRFieldAggregate,
                                        CSRStatus)

from bitqan.system.features import FEATURE_PRESENT_BITS, FEATURE_VERSION, FEATURES

FEATURE_VERSION_BITS = 32


class FeatureRegisters(LiteXModule):
    """The register block `feature`: what the build has.

    Parameters:
        built: the features built, by name, as features.built() gives them.

    Registers (prefixed by the block's name `feature`):
        version  CSRStatus, FEATURE_VERSION: the layout of this block.
        present  CSRStatus of FEATURE_PRESENT_BITS: a field of one bit per
                 feature, 1 where it is built.
    Constant: version, FEATURE_VERSION, which LiteX names FEATURE_VERSION
    (ARCH-081).

    No stream, no record. Clock domain: sys, with no logic: both values
    are constants, the same in reset and after it, and a write changes
    neither.
    """

    def __init__(self, built):
        """Builds the block; the parameter is the class's."""
        self.version = CSRStatus(FEATURE_VERSION_BITS, reset=FEATURE_VERSION,
                                 description="The layout of this block, `FEATURE_VERSION`.")

        # feature_present: its width the block's, FEATURE_PRESENT_BITS; a
        # field a feature, named as it, at its bit (ARCH-131). The fields
        # are set after the register is made, for the export alone, which
        # writes them into csr.h and csr.go: they carry no signal, and the
        # register's value is the constant below.
        value = sum(1 << f.bit for f in FEATURES if f.name in built)
        self.present = CSRStatus(FEATURE_PRESENT_BITS, reset=value, description=(
            "The features built, a field each; a feature left out reads 0, and so do a retired "
            "bit and every bit above the last feature's."))
        self.present.fields = CSRFieldAggregate(
            [CSRField(f.name, size=1, offset=f.bit, reset=int(f.name in built),
                      description=f"The feature `{f.name}` is built.") for f in FEATURES],
            CSRAccess.ReadOnly)

        # Both values constants of the build, driven as such.
        self.comb += [self.version.status.eq(FEATURE_VERSION), self.present.status.eq(value)]
        self.layout = CSRConstant(FEATURE_VERSION, name="version")
