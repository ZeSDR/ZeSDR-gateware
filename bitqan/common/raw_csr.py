#
# raw_csr.py: a write strobe, or a register its block reads and writes itself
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
# The library's RawCSR: a register that is no CSRStorage or CSRStatus. LiteX's
# bare CSR has neither a description, nor a reset value to show, nor fields;
# the export and the register tables need all three. Two kinds:
#   strobe  a write acts, a read gives 0: a commit register `<block>_apply`
#           with a bit a member (REG-003, ARCH-056), a clear;
#   raw     the block implements the read and the write itself, as the
#           GEM's write-one-to-clear registers.
# What a write gives the block comes out of a register, a clock after the
# write: the bus's decoder never reaches the block's logic (REG-002).
# A RawCSR is one bus word; LiteX's files call it `rw`.

from migen import If, Signal

from litex.soc.interconnect.csr import CSR, CSRAccess, CSRFieldAggregate, _CompoundCSR

# The two kinds.
RAW_CSR_ACCESSES = ("strobe", "raw")


class RawCSR(_CompoundCSR):
    """A write strobe, or a register whose read and write its block makes.

    size:        the register's bits, at most a bus word.
    name:        its name in the block (LiteX prefixes the block's).
    description: its text for the documents; required.
    access:      "strobe" or "raw".
    fields:      LiteX CSRFields, for the documents and the header's field
                 functions; their signals carry what a write gave.
    n:           the register's place in its block, in bus words (every
                 register has one).

    Signals, all in sys:
      strobe  out, `size` bits, "strobe" only: the written word for the
              one clock after the write, 0 in every other.
      re      out, "raw" only: high for the one clock after a write.
      r       out, `size` bits, "raw" only: the word written, from the
              clock after the write on.
      w       in, `size` bits, "raw" only: what a read gives; a register's
              output of the block.
    A field's signal is its part of `strobe` or of `r`.
    """

    # What a read gives after reset, as the export shows it: 0, for a
    # strobe and for every raw register's block alike.
    reset = 0

    def __init__(self, size, name, description, access, fields=None, n=None):
        """Builds the register; the parameters are the class's. Raises
        ValueError for an unknown access, a missing description, or fields
        wider than `size`."""
        if access not in RAW_CSR_ACCESSES:
            raise ValueError(f"access is one of {RAW_CSR_ACCESSES}")
        if not description:
            raise ValueError("a register is described")
        _CompoundCSR.__init__(self, size, name, n)
        self.description = description
        self.access = access

        # What a write gives, and for a raw register what a read gives.
        if access == "strobe":
            self.strobe = Signal(size)
            written = self.strobe
        else:
            self.re = Signal()
            self.r = Signal(size, reset_less=True)
            self.w = Signal(size)
            written = self.r

        # The fields: their offsets checked against the size, their signals
        # their parts of what was written.
        if fields:
            self.fields = CSRFieldAggregate(fields, CSRAccess.ReadWrite)
            if self.fields.get_size() > size:
                raise ValueError(f"the fields of {self.name} are wider than {size} bits")
            for field in fields:
                self.comb += field.eq(written[field.offset:field.offset + field.size])

    def do_finalize(self, busword, ordering):
        """Makes the register's one bus word, when LiteX builds the block's
        bank, and registers what a write gives. `ordering` is LiteX's and
        has no use for one word."""
        if self.size > busword:
            raise ValueError(f"{self.name} is wider than a bus word")
        word = CSR(self.size, self.name)
        self.simple_csrs.append(word)

        # A strobe: the written word for one clock, a read 0.
        if self.access == "strobe":
            self.sync += self.strobe.eq(0)
            self.sync += If(word.re, self.strobe.eq(word.r))
            return

        # A raw register: the write's strobe and word registered, a read
        # the block's `w`.
        self.sync += self.re.eq(word.re)
        self.sync += If(word.re, self.r.eq(word.r))
        self.comb += word.w.eq(self.w)
