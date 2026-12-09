#
# go.py: the register export's Go package, csr.go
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
# csr.go, the registers for zesdr-server's internal/regs (ARCH-043,
# ARCH-098): a type per block with a field per register, an array of a
# bank's type per array of banks, the blocks' opening at the build's
# bases, and every address, reset value, field and build constant as a
# Go constant. With the features a build may leave out (ARCH-131), the
# opening reads the block
# `feature` first, refuses a version it was not written for, and leaves a
# block whose feature is not built nil; the table Features holds every
# feature with its bit, its block's node and its slot, and the block's
# type answers which features and which slots' users are built.

import json
from pathlib import Path
from string import Template

from bitqan.common.export.banks import EXPORT_BANK_MEMBER, layout
from bitqan.common.export.features import (FEATURE_BLOCK, FEATURE_CONSTANT,
                                           FEATURE_PRESENT_REGISTER, FEATURE_VERSION_REGISTER)
from bitqan.common.export.rows import EXPORT_PAGING, EXPORT_WORD_BITS, EXPORT_WORD_SIZE, EXPORT_WRITTEN, \
    node_of, refuse, text_of
from bitqan.common.generated import go_comment, go_head, go_name

# The file, below the tree's directory.
EXPORT_GO = Path("csr.go")

# The Go package csr.go is in, zesdr-server's internal/regs (ARCH-099), and
# the widest register its accessors take: two words, a uint64.
EXPORT_GO_PACKAGE = "regs"
EXPORT_GO_BITS_MAX = 64

# The generated Go kinds of a register's or a field's value, by (read
# only, a field): a register is read and written, or read alone; a field
# got and set, or got alone. A kind's name ends in its width in bits.
EXPORT_GO_KINDS = {(False, False): "Register", (True, False): "ReadOnly",
                   (False, True): "Field", (True, True): "ReadOnlyField"}

# The table of the features a build may leave out, and its row's type
# (ARCH-131).
EXPORT_GO_FEATURES = "Features"
EXPORT_GO_FEATURE_INFO = "FeatureInfo"

# The generated Go text of a kind (kind_text()): a field's type, Get and
# Set; a register's type, Read and Write; and their comments. The names
# are kind_text()'s.
EXPORT_GO_FIELD_COMMENT = Template(
    "$kind is a field of a $register: the register, the field's first bit and its mask.")
EXPORT_GO_FIELD = Template("""
${comment}type $kind struct {
\tr     $register
\tshift $value
\tmask  $value
}

// Get reads the field.
func (f $kind) Get() $value {
\treturn f.r.Read() >> f.shift & f.mask
}
""")
EXPORT_GO_SET_COMMENT = (
    "Set writes value into the field and keeps the register's other bits: a read, a change "
    "and a write of the register. The bits of value beyond the field are dropped, as csr.h "
    "drops them.")
EXPORT_GO_FIELD_SET = Template("""
${comment}func (f $kind) Set(value $value) {
\tf.r.Write(f.r.Read()&^(f.mask<<f.shift) | value&f.mask<<f.shift)
}
""")
EXPORT_GO_REGISTER_COMMENT = Template(
    "$kind is a register of $words word$plural$only: its block's window and its offset in it.")
EXPORT_GO_READ_COMMENT = "Read reads the register"
EXPORT_GO_READ_TWO = (
    ", the lower word first; the words are two reads, not one instant, so a reader of a value "
    "that moves reads it again until its upper word holds")
EXPORT_GO_REGISTER = Template("""
${comment}type $kind struct {
\tw      Window
\toffset uint32
}

${read_comment}func (r $kind) Read() $value {
\treturn $reads
}
""")
EXPORT_GO_REGISTER_WRITE = Template("""
// Write writes value into the register$lower.
func (r $kind) Write(value $value) {
${stores}}
""")

# The generated Go text of an array of banks (bank()): the bank's
# type and constructor, the block's field of the array, and the loop that
# fills it.
EXPORT_GO_BANK_COMMENT = Template("$bank is one bank of ${whose}_*, as mapped: a field per register.")
EXPORT_GO_NEW_BANK_COMMENT = Template(
    "new$bank returns a bank of ${whose}_* on the block's window w, at the offset at in it.")
EXPORT_GO_BANK = Template("""
${comment}type $bank struct {
${members}}

${new_comment}func new$bank(w Window, at uint32) $bank {
\tvar b $bank
${statements}\treturn b
}
""")
EXPORT_GO_BANKS_COMMENT = Template(
    "$field holds the $count banks ${whose}_*, bank n at ${bank}Address + n*${bank}Stride.")
EXPORT_GO_BANKS_FIELD = Template("${comment}\t$field [$length]$bank\n")
EXPORT_GO_BANKS_LOOP = Template("""\tfor n := range b.$field {
\t\tb.$field[n] = new$bank(w, ${bank}Address-$base+uint32(n)*${bank}Stride)
\t}
""")


def kind_name(words, read_only, field=False):
    """The name of the generated type of a register (or of a field of
    one) of `words` words, read only or not: Register32, ReadOnly64,
    Field32, ReadOnlyField64."""
    return f"{EXPORT_GO_KINDS[read_only, field]}{EXPORT_WORD_BITS * words}"


def kind_text(words, read_only, field):
    """The declaration of a kind (kind_name()) and its methods: a register is
    its block's window and its offset, read and written whole, the lower
    word first (ARCH-055); a field is its register, its first bit and its
    mask, written by a read, a change and a write of its register, as
    csr.h's are."""
    names = {"kind": kind_name(words, read_only, field),
             "register": kind_name(words, read_only),
             "value": "uint64" if words > 1 else "uint32"}

    # A field: its register's value, its place, Get and, writable, Set.
    if field:
        text = EXPORT_GO_FIELD.substitute(
            names, comment=go_comment(EXPORT_GO_FIELD_COMMENT.substitute(names)))
        if not read_only:
            text += EXPORT_GO_FIELD_SET.substitute(names, comment=go_comment(EXPORT_GO_SET_COMMENT))
        return text

    # A register: its window and offset, Read and, writable, Write, word
    # by word, the lower first.
    two = words > 1
    reads = [f"{names['value']}(r.w.Read(r.offset{offset(n)}))<<{EXPORT_WORD_BITS * n}" if n else
             (f"{names['value']}(r.w.Read(r.offset))" if two else "r.w.Read(r.offset)")
             for n in range(words)]
    stores = "".join(f"\tr.w.Write(r.offset{offset(n)}, "
                     + (f"uint32(value{f'>>{EXPORT_WORD_BITS * n}' if n else ''})" if two else "value")
                     + ")\n" for n in range(words))
    about = EXPORT_GO_REGISTER_COMMENT.substitute(
        names, words=words, plural="s" if two else "", only=", read only" if read_only else "")
    text = EXPORT_GO_REGISTER.substitute(
        names, comment=go_comment(about), reads=" | ".join(reads),
        read_comment=go_comment(EXPORT_GO_READ_COMMENT + (EXPORT_GO_READ_TWO if two else "") + "."))
    if not read_only:
        text += EXPORT_GO_REGISTER_WRITE.substitute(
            names, stores=stores, lower=", the lower word first" if two else "")
    return text


def offset(n):
    """The Go text added to a register's offset for its word n: none for
    the first, `+0x4` for the second."""
    return f"+0x{EXPORT_WORD_SIZE * n:x}" if n else ""


def register(block, stem, name, row, at, whose, kinds):
    """The constants and the code of one register in csr.go: its address
    and reset value; per field its shift and width; its field in its
    struct (its block's or its bank's), of a kind (kind_name()) or, with
    fields, of a type of its own that embeds the kind and holds a field per
    field; and the statements of the constructor that fill it.

    block:  the block's name, for a refusal.
    stem:   the Go name its constants and its own type begin with.
    name:   its name in its struct.
    row:    its row (in a bank, the first bank's).
    at:     the Go expression of its offset in the block's window.
    whose:  its name for the comments (slot_<n>_port).
    kinds:  the set of the kinds used, (words, read only, field), which
            this adds to.
    Returns (the const block's entries, the types' names, the struct's
    field, the type's text, the constructor's statements). Raises
    ValueError for a register wider than EXPORT_GO_BITS_MAX, or a field
    whose name its register's own methods take.
    """
    if row.size > EXPORT_GO_BITS_MAX:
        raise refuse(block, row.name, f"{row.size} bits, wider than Go's accessors take")
    field_name, kind = go_name(name), kind_name(row.words, row.read_only)
    kinds.add((row.words, row.read_only, False))
    first = ", the first bank's" if "<n>" in whose else ""
    entries = [(f"{stem}Address", f"0x{row.origin:x}", f"the address of {whose}{first}"),
               (f"{stem}Reset", f"0x{row.reset:x}", f"the value of {whose} after reset")]
    fields = row.fields.fields if hasattr(row, "fields") else []
    member = (go_comment(f"{field_name} is {whose}: {text_of(row.description)}", "\t") +
              f"\t{field_name} {stem if fields else kind}\n")

    # The statements: the register, then each field on it.
    target = f"b.{field_name}"
    statements = f"\t{target}{'.' + kind if fields else ''} = {kind}{{w, {at}}}\n"
    if not fields:
        return entries, [], member, "", statements
    kinds.add((row.words, row.read_only, True))
    field_kind = kind_name(row.words, row.read_only, field=True)
    members = ""
    for field in fields:
        if go_name(field.name) in ("Read", "Write"):
            raise refuse(block, row.name, f"a field named {field.name}, which its register's method takes")
        fstem = stem + go_name(field.name)
        entries += [(f"{fstem}Shift", field.offset, f"the first bit of {whose}_{field.name}"),
                    (f"{fstem}Bits", field.size, f"the bits of {whose}_{field.name}")]
        members += (go_comment(f"{go_name(field.name)} is {whose}_{field.name}: {text_of(field.description)}", "\t") +
                    f"\t{go_name(field.name)} {field_kind}\n")
        statements += (f"\t{target}.{go_name(field.name)} = "
                       f"{field_kind}{{{target}.{kind}, {fstem}Shift, 1<<{fstem}Bits - 1}}\n")
    text = f"\n// {stem} is {whose}, with its fields.\ntype {stem} struct {{\n\t{kind}\n{members}}}\n"
    return entries, [stem], member, text, statements


def bank(soc, block, word, count, stride, registers, kinds):
    """An array of banks in csr.go: the bank's type, a field per register,
    and its constructor on the block's window at a bank's offset; the
    address of the first bank and the stride; the array's field in the
    block's struct, of the block's count, and the loop of the block's
    constructor that fills it.

    soc:              the design, for the block's count constant.
    block, word:      the block's name and the banks' word ("" for none).
    count, stride:    the banks and the bytes from one to the next.
    registers:        the first bank's [(name in the bank, row)].
    kinds:            as register()'s.
    Returns register()'s five, for the array.
    """
    bank_type = go_name(f"{block}_{word or EXPORT_BANK_MEMBER}")
    field_name = go_name(word or EXPORT_BANK_MEMBER)
    whose = f"{block}_{word}<n>"
    entries = [(f"{bank_type}Address", f"0x{registers[0][1].origin:x}",
                f"the address of {whose}, the first bank's start"),
               (f"{bank_type}Stride", f"0x{stride:x}", f"the bytes from one bank {whose} to the next")]
    types, members, own_types, statements = [bank_type, f"new{bank_type}"], "", "", ""

    # The bank's registers, each at its offset from the bank's start.
    for name, row in registers:
        at = f"at + {go_name(f'{block}_{word or EXPORT_BANK_MEMBER}_{name}')}Address - {bank_type}Address"
        more, names, member, own, made = register(block, go_name(f"{block}_{word or EXPORT_BANK_MEMBER}_{name}"),
                                                     name, row, at, f"{whose}_{name}", kinds)
        entries += more
        types += names
        members += member
        own_types += own
        statements += made

    # The bank's type and constructor; the block's array and its loop.
    has_count = soc.constants.get(f"{block.upper()}_COUNT") is not None
    names = {"bank": bank_type, "whose": whose, "field": field_name, "count": count,
             "length": f"{go_name(block)}Count" if has_count else str(count),
             "base": f"{go_name(block)}Base"}
    text = EXPORT_GO_BANK.substitute(
        names, members=members, statements=statements,
        comment=go_comment(EXPORT_GO_BANK_COMMENT.substitute(names)),
        new_comment=go_comment(EXPORT_GO_NEW_BANK_COMMENT.substitute(names))) + own_types
    member = EXPORT_GO_BANKS_FIELD.substitute(
        names, comment=go_comment(EXPORT_GO_BANKS_COMMENT.substitute(names), "\t"))
    return entries, types, member, text, EXPORT_GO_BANKS_LOOP.substitute(names)


def constant(name, value):
    """A build constant's entry in csr.go, or None for one without a value
    (a flag of LiteX's): an int as a number, a str as a Go string."""
    if value is None:
        return None
    literal = json.dumps(value if isinstance(value, str) else int(value), ensure_ascii=True)
    return go_name(name.lower()), literal, f"the build's constant {name}"


def opening(name, gated):
    """The statements of openBlocks that open one block: on the window
    open gives for its node, at the build's base, its struct made on it;
    a block of a feature only where the feature's field reads 1, its
    struct then pointed to.

    name: the block's name. gated: {block: its feature's field in Go}.
    Returns the statements."""
    block = go_name(name)
    made = (f"\t\tv := new{block}(w)\n\t\tb.{block} = &v\n" if name in gated
            else f"\t\tb.{block} = new{block}(w)\n")
    text = (f"\tif w, err := open({block}Node, {block}Base, BlockSize); err != nil {{\n"
            f"\t\treturn nil, err\n\t}} else {{\n{made}\t}}\n")
    if name not in gated:
        return text
    inner = "".join(f"\t{line}\n" for line in text.splitlines())
    present = f"b.{go_name(FEATURE_BLOCK)}.{go_name(FEATURE_PRESENT_REGISTER)}.{gated[name]}"
    return f"\tif {present}.Get() != 0 {{\n{inner}\t}}\n"


def version_check():
    """The statements of openBlocks that refuse a version of the block
    `feature` other than the one csr.go was written for, before any other
    block is opened (ARCH-131)."""
    block, constant = go_name(FEATURE_BLOCK), go_name(FEATURE_CONSTANT.lower())
    return (f"\tif v := b.{block}.{go_name(FEATURE_VERSION_REGISTER)}.Read(); v != {constant} {{\n"
            f"\t\treturn nil, fmt.Errorf(\"register block %s: version %d, this program knows %d\", "
            f"{block}Node, v, {constant})\n\t}}\n")


def feature_code(features, users):
    """The table of the features, EXPORT_GO_FEATURES, a row of the type
    EXPORT_GO_FEATURE_INFO each, and the three functions of the block
    `feature`'s type: Has by the fields of feature_present, Built and
    SlotBuilt over the table.

    features: write()'s. users: the names of the blocks of the class user;
    a feature's node is its register block's where that is one of them.
    Returns the text."""
    block, present = go_name(FEATURE_BLOCK), go_name(FEATURE_PRESENT_REGISTER)
    register = f"{FEATURE_BLOCK}_{FEATURE_PRESENT_REGISTER}"
    table, info = EXPORT_GO_FEATURES, EXPORT_GO_FEATURE_INFO

    # The table: per feature its name, its field's shift, its block's
    # node or none, and its slot.
    def row(name, register_block, slot):
        """One feature's row of the table: name, register_block and slot
        as features gives them. Returns the row's line of Go."""
        node = f"{go_name(register_block)}Node" if register_block in users else '""'
        return f'\t{{Name: "{name}", Shift: {block}{present}{go_name(name)}Shift, Node: {node}, Slot: {slot}}},\n'
    text = (go_comment(f"{info} is a feature a build may leave out, as the top level's table of "
                       "features gives it (ARCH-131).")
            + f"type {info} struct {{\n"
            f"\t// Name is its name, its field's of {register}.\n\tName string\n"
            f"\t// Shift is its field's first bit in {register}.\n\tShift uint32\n"
            '\t// Node is the node of its register block, "" where user space\n'
            "\t// opens none.\n\tNode string\n"
            "\t// Slot is the slot of its user.\n\tSlot int\n}\n\n"
            + go_comment(f"{table} are the features a build may leave out, every one, built or not, "
                         "in the order of their bits.")
            + f"var {table} = []{info}{{\n{''.join(row(name, block, slot) for name, _, block, slot in features)}}}\n")

    # Has by the fields; Built and SlotBuilt over the table.
    has = "".join(f'\tcase "{name}":\n\t\treturn f.{present}.{go_name(name)}.Get() != 0\n'
                  for name, _, _, _ in features)
    text += ("\n" + go_comment(f"Has reports whether the build has the feature named, as its field of "
                               f"{register} reads: false for a name no feature has.")
             + f"func (f {block}) Has(name string) bool {{\n\tswitch name {{\n{has}\t}}\n\treturn false\n}}\n\n"
             + go_comment("Built returns the names of the features the build has, in the order of their bits.")
             + f"func (f {block}) Built() []string {{\n\tvar built []string\n"
             f"\tfor _, info := range {table} {{\n\t\tif f.Has(info.Name) {{\n"
             "\t\t\tbuilt = append(built, info.Name)\n\t\t}\n\t}\n\treturn built\n}\n\n"
             + go_comment("SlotBuilt reports whether the user of slot n is built: false for a slot whose user "
                          "is a feature the build lacks, true for every other slot.")
             + f"func (f {block}) SlotBuilt(n int) bool {{\n\tfor _, info := range {table} {{\n"
             "\t\tif info.Slot == n {\n\t\t\treturn f.Has(info.Name)\n\t\t}\n\t}\n\treturn true\n}\n")
    return "\n" + text


def file_text(soc, users, rows, features):
    """csr.go: for zesdr-server's internal/regs, the
    blocks of the class user, each a struct with a field per register
    (each a value with Read and Write, its fields Get and Set as fields of
    it; an array of banks an array of a bank's type, of the block's count,
    beside them), made
    by the block's constructor on its window; Blocks, a field per block,
    which openBlocks fills in the order of the blocks' places, each opened
    at the build's base and size (the address check, ARCH-043); per block
    its node and base, per register its address and reset value, per
    field its shift and width, and the build's constants. Nothing of the
    package is state: the blocks are values that regs.Open returns.

    With features (ARCH-131), openBlocks opens `feature` first and
    refuses a version other than the build's constant; a block of a
    feature is a pointer in Blocks, opened only where its field of
    feature_present reads 1, nil otherwise; Features, the table of the
    features, a FeatureInfo each; the type of `feature` has Has, Built
    and SlotBuilt.

    users:    the names of the blocks of the class user, in order.
    rows:     per block of the class user, its rows.
    features: write()'s.
    Returns the text. Raises ValueError where two names fall together.
    """
    text = go_head(EXPORT_GO.name, "the register blocks' accessors for Go",
                   EXPORT_WRITTEN + " The package's own code opens the blocks (regs.Open) and gives "
                   "them their windows.", "the register export", EXPORT_GO_PACKAGE)
    regions = soc.csr_regions
    gated = {block: go_name(name) for name, _, block, _ in features if block in users}
    order = sorted(users, key=lambda name: name != FEATURE_BLOCK) if features else users
    if features:
        text += '\nimport "fmt"\n'

    # The window, the blocks and their opening, `feature` first and its
    # version checked where the build has features.
    text += ("\n// Window is one register block, as mapped.\ntype Window interface {\n"
             "\t// Read reads the word at offset in the block.\n\tRead(offset uint32) uint32\n"
             "\t// Write writes value into the word at offset in the block.\n\tWrite(offset, value uint32)\n}\n"
             "\n// Blocks are the build's blocks user space may open, a field per block,\n"
             "// in the order of their places" + (", a block of a feature nil where\n"
                                                   "// the build lacks the feature" if gated else "") + ".\n"
             "type Blocks struct {\n")
    width = max((len(go_name(name)) for name in users), default=0)
    text += "".join(f"\t{go_name(name):<{width}} {'*' if name in gated else ''}{go_name(name)}\n"
                    for name in users)
    text += ("}\n\n// openBlocks returns the build's blocks, each made on the window that\n"
             "// open gives for its node in the device tree, the build's base and its\n"
             "// size; the first error ends it.\n"
             "func openBlocks(open func(node string, base, size uint32) (Window, error)) (*Blocks, error) {\n"
             "\tvar b Blocks\n")
    for name in order:
        text += opening(name, gated)
        if features and name == FEATURE_BLOCK:
            text += version_check()
    text += "\treturn &b, nil\n}\n"

    # Each block's struct, its constructor and its registers' types, the
    # kinds they use, and every constant in one block.
    entries = [("WordSize", EXPORT_WORD_SIZE, "a register word's bytes"),
               ("BlockSize", f"0x{EXPORT_PAGING:x}", "a block's size")]
    types, code, kinds = ["Window", "Blocks"], "", set()
    for name in users:
        block = go_name(name)
        types.append(block)
        entries += [(f"{block}Node", f'"{node_of(name)}"',
                     f"the node of {name} in the device tree, as UIO names its device"),
                    (f"{block}Base", f"0x{regions[name].origin:x}", f"the build's base of {name}")]
        members, own_types, statements = "", "", ""
        for item in layout(soc, name, rows[name]):
            if item[0] == "register":
                row = item[1]
                more, names, member, own, made = register(
                    name, go_name(f"{name}_{row.name}"), row.name, row,
                    f"{go_name(f'{name}_{row.name}')}Address - {block}Base", f"{name}_{row.name}", kinds)
            else:
                more, names, member, own, made = bank(soc, name, *item[1:], kinds)
            entries += more
            types += names
            members += member
            own_types += own
            statements += made
        code += (f"\n// {block} is the register block {name}, as mapped: a field per register,\n"
                 f"// an array of banks one field.\n"
                 f"type {block} struct {{\n{members}}}\n"
                 f"\n// new{block} returns the block {name} on its window w.\n"
                 f"func new{block}(w Window) {block} {{\n\tvar b {block}\n{statements}\treturn b\n}}\n" + own_types)
        if features and name == FEATURE_BLOCK:
            code += feature_code(features, users)
    types += [kind_name(words, read_only, field) for words, read_only, field in kinds]
    entries += filter(None, (constant(name, value) for name, value in soc.constants.items()))
    names = [entry[0] for entry in entries] + types + ["openBlocks"] + [f"new{go_name(name)}" for name in users]
    names += [EXPORT_GO_FEATURE_INFO, EXPORT_GO_FEATURES] if features else []
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise refuse("-", "-", f"names that fall together in {EXPORT_GO.name}: {twice}")
    text += "".join(kind_text(*kind) for kind in sorted(kinds))
    lines = "".join(f"\n{go_comment(f'{name}: {meaning}', chr(9))}\t{name} = {value}\n"
                    for name, value, meaning in entries)
    return text + code + f"\nconst ({lines})\n"


def files(soc, users, rows, features):
    """csr.go: {path: text}; the parameters are file_text()'s."""
    return {EXPORT_GO: file_text(soc, users, rows, features)}
