#
# format.py: Format, one description of a packet format, laid out and checked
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
# The library's Format and the software interface's description classes: a
# packet format is described once, as plain data, and the gateware's header,
# the C header, the Python reader and a document's table are made from it
# (FMT-001, ARCH-042). This module holds the five classes a description is
# written with, the one rule that places its fields, and the checks that refuse
# a description that breaks a rule; every other part works from its Layout, so
# nothing is made from a description that was not checked.
#
# The one rule of placement: the fields follow each other without a gap,
# the first at bit 0 of byte 0, and bit b is bit b mod 8 of byte b / 8.
# So a number of 16, 32 or 64 bits that starts at a byte is little-endian,
# as an x86-64 machine holds it (FMT-002, ARCH-041); a description
# has nothing to say an order, an offset or a size with.
#
# It imports Python's standard library alone, so that a host tool reads a
# description without Migen or LiteX (ARCH-081).

import hashlib
import importlib.util
import json
import re
from dataclasses import dataclass
from pathlib import Path

from bitqan.common import packet_types

# The kinds of a field.
KINDS = ("uint", "int", "type", "reserved")

# A name: a lower-case identifier; and the parts LiteX's Header reads as
# halves of another field.
NAME = re.compile(r"[a-z][a-z0-9_]*\Z")
HALVES = ("_lsb", "_msb")

# A field's widths, the type field's width, and a constant's limit.
FIELD_BITS_MAX = 64
TYPE_BITS = 16
CONSTANT_LIMIT = 2**64

# The name of a gap, and of the header's record.
RESERVED = "reserved"
HEADER = "header"

# What every description module binds its formats to, where the
# descriptions are found below a root, and the one package without one.
FORMATS = "FORMATS"
DESCRIPTION = "format.py"
LIBRARY = "common"

# The length of the descriptions' version, in hexadecimal digits.
DIGEST_DIGITS = 16


# The classes a description is written with ---------------------------------

@dataclass(frozen=True)
class Value:
    """A named value of a field: its name, its number, its meaning."""
    name: str
    number: int
    summary: str


@dataclass(frozen=True)
class Field:
    """A field: its name (`reserved` for a gap), its width in bits, its
    kind (one of KINDS), its meaning, and its named values."""
    name: str
    bits: int
    kind: str
    summary: str = ""
    values: tuple = ()


@dataclass(frozen=True)
class Element:
    """What a body is made of: its name, its meaning, its fields in their
    order."""
    name: str
    summary: str
    fields: tuple


@dataclass(frozen=True)
class Constant:
    """A number that belongs to a format and is no field."""
    name: str
    value: int
    summary: str


@dataclass(frozen=True)
class Format:
    """A packet format or a stored structure: its name (the prefix of
    everything made from it), its meaning, the registry's entries it is
    sent as, its header's fields, its elements and its constants."""
    name: str
    summary: str
    types: tuple = ()
    fields: tuple = ()
    elements: tuple = ()
    constants: tuple = ()

    def constant_values(self):
        """The format's constants by name.

        Returns a dict, {name: value}."""
        return {constant.name: constant.value for constant in self.constants}


# What the layout gives -----------------------------------------------------

@dataclass(frozen=True)
class Place:
    """A field and its place in its record: its first bit, counted from
    bit 0 of byte 0."""
    field: Field
    bit: int

    @property
    def byte(self):
        """The first byte the field touches."""
        return self.bit // 8

    @property
    def shift(self):
        """The field's first bit in that byte."""
        return self.bit % 8

    @property
    def span(self):
        """The bytes the field touches."""
        return (self.shift + self.field.bits + 7) // 8


@dataclass(frozen=True)
class Record:
    """A record laid out: the header or an element; its name, its size in
    bytes, and the places of its fields in their order."""
    name: str
    size: int
    places: tuple


@dataclass(frozen=True)
class Layout:
    """A format laid out and checked: the format, its types by name as
    numbers, its header's record and one record per element."""
    format: Format
    types: dict
    header: Record
    elements: tuple


# The checks ----------------------------------------------------------------

def _refuse(format_name, record, field, problem):
    """A ValueError whose text names the format, the record and the
    field."""
    return ValueError(f"format {format_name}, record {record}, field {field}: {problem}")


def check_registry():
    """Checks the registry: every number of TYPE_BITS bits and used once,
    every name an identifier and used once, 0 the entry `none`. Raises
    ValueError."""
    numbers = [number for number, _, _ in packet_types.TYPES]
    names = [name for _, name, _ in packet_types.TYPES]
    if any(not 0 <= number < 1 << TYPE_BITS for number in numbers):
        raise ValueError(f"registry: a number outside 0 to {(1 << TYPE_BITS) - 1}")
    if len(set(numbers)) != len(numbers) or len(set(names)) != len(names):
        raise ValueError("registry: a number or a name used twice")
    if any(not NAME.match(name) for name in names):
        raise ValueError("registry: a name that is no identifier")
    if dict(zip(numbers, names)).get(0) != "none":
        raise ValueError("registry: 0 is not the entry none")


def type_number(name):
    """A registry entry's number, by its name. Raises ValueError for a
    name the registry lacks."""
    for number, entry, _ in packet_types.TYPES:
        if entry == name:
            return number
    raise ValueError(f"registry: no type {name!r}")


def _check_field(format_name, record, field):
    """Checks one field: its name, its width, its kind, its meaning and its
    named values."""
    def refuse(problem):
        """The refusal of this field."""
        return _refuse(format_name, record, field.name, problem)

    if not NAME.match(field.name) or any(half in field.name for half in HALVES):
        raise refuse("the name is no identifier, or holds _lsb or _msb")
    if not 1 <= field.bits <= FIELD_BITS_MAX:
        raise refuse(f"{field.bits} bits, not 1 to {FIELD_BITS_MAX}")
    if field.kind not in KINDS:
        raise refuse(f"the kind {field.kind!r} is not one of {KINDS}")
    if (field.name == RESERVED) != (field.kind == RESERVED):
        raise refuse("`reserved` is a name if and only if it is the kind")
    if field.kind != RESERVED and not field.summary:
        raise refuse("no meaning")
    if field.kind == RESERVED and field.values:
        raise refuse("a reserved field has no values")
    low, high = ((-2**(field.bits - 1), 2**(field.bits - 1)) if field.kind == "int"
                 else (0, 2**field.bits))
    for value in field.values:
        if not NAME.match(value.name) or not low <= value.number < high:
            raise refuse(f"the value {value.name!r} is no identifier or does not fit")


def _place(format_name, record, fields):
    """Checks a record's fields and places them by the one rule; returns
    the Record. Raises ValueError for a name used twice, a record without
    a field, or one that is not whole bytes."""
    if not fields:
        raise _refuse(format_name, record, "-", "no field")
    names = [field.name for field in fields if field.kind != RESERVED]
    if len(set(names)) != len(names):
        raise _refuse(format_name, record, "-", "a name used twice")
    places, bit = [], 0
    for field in fields:
        _check_field(format_name, record, field)
        places.append(Place(field, bit))
        bit += field.bits
    if bit % 8:
        raise _refuse(format_name, record, "-", f"{bit} bits are not whole bytes")
    return Record(record, bit // 8, tuple(places))


def _check_types(format):
    """Checks the type: a format with `types` has a header whose first
    field is `type`, 16 bits, of the kind `type`; no other field has that
    kind; each type is a registry entry other than `none`."""
    every = [(HEADER, f) for f in format.fields] + [
        (e.name, f) for e in format.elements for f in e.fields]
    typed = [(record, f) for record, f in every if f.kind == "type"]
    first = format.fields[0] if format.fields else None
    if format.types:
        if first is None or (first.name, first.bits, first.kind) != ("type", TYPE_BITS, "type"):
            raise _refuse(format.name, HEADER, "type", "a typed format starts with `type`, 16 bits")
        if len(typed) != 1:
            raise _refuse(format.name, typed[-1][0], typed[-1][1].name, "a second type field")
        for name in format.types:
            if name == "none" or name not in {entry for _, entry, _ in packet_types.TYPES}:
                raise _refuse(format.name, HEADER, "type", f"{name!r} is no registry entry")
    elif typed:
        raise _refuse(format.name, typed[0][0], typed[0][1].name, "a type field without types")


def _check_names(format):
    """Checks the format's own names: its name, its elements', constants'
    and values' names, each used once in the format."""
    if not NAME.match(format.name):
        raise _refuse(format.name, "-", "-", "the format's name is no identifier")
    if not format.summary:
        raise _refuse(format.name, "-", "-", "no meaning")
    fields = list(format.fields) + [f for e in format.elements for f in e.fields]
    names = ([e.name for e in format.elements] + [c.name for c in format.constants] +
             [v.name for f in fields for v in f.values])
    if len(set(names)) != len(names):
        raise _refuse(format.name, "-", "-", "an element's, a constant's or a value's name used twice")
    for name in [e.name for e in format.elements] + [c.name for c in format.constants]:
        if not NAME.match(name) or name == HEADER:
            raise _refuse(format.name, name, "-", "the name is no identifier, or is `header`")
    for element in format.elements:
        if not element.summary:
            raise _refuse(format.name, element.name, "-", "no meaning")


def layout(format):
    """The format's Layout, after every check of the description and of the
    registry. Raises ValueError whose text names the format, the record
    and the field."""
    # The registry, the names and the type.
    check_registry()
    _check_names(format)
    _check_types(format)

    # The records, each placed by the one rule and whole bytes.
    header = _place(format.name, HEADER, format.fields)
    elements = tuple(_place(format.name, e.name, e.fields) for e in format.elements)

    # The constants.
    for constant in format.constants:
        if not 0 <= constant.value < CONSTANT_LIMIT or not constant.summary:
            raise _refuse(format.name, constant.name, "-", "a constant out of range or without meaning")
    return Layout(format, {name: type_number(name) for name in format.types}, header, elements)


# All descriptions ----------------------------------------------------------

def c_names(lay):
    """The names the C header of a laid-out format defines, in upper case
    for a constant and in lower case for a function."""
    upper = lay.format.name.upper()
    names = [f"{upper}_HEADER_SIZE"]
    for place in lay.header.places:
        field = place.field
        if field.kind == RESERVED:
            continue
        stem = f"{upper}_{field.name.upper()}"
        names += [f"{stem}_OFFSET", f"{stem}_BITS",
                  f"{lay.format.name}_get_{field.name}", f"{lay.format.name}_set_{field.name}"]
        if place.shift or field.bits % 8:
            names += [f"{stem}_SHIFT", f"{stem}_MASK"]
        names += [f"{stem}_{value.name.upper()}" for value in field.values]
    names += [f"{upper}_{constant.name.upper()}" for constant in lay.format.constants]
    for element in lay.elements:
        stem = f"{upper}_{element.name.upper()}"
        names += [f"{stem}_SIZE", f"{lay.format.name}_{element.name}_pack",
                  f"{lay.format.name}_{element.name}_unpack"]
        for place in element.places:
            if place.field.kind != RESERVED:
                names.append(f"{stem}_{place.field.name.upper()}_BITS")
                names += [f"{stem}_{place.field.name.upper()}_{value.name.upper()}"
                          for value in place.field.values]
    return names


def _load(path):
    """The formats a description module binds to FORMATS."""
    spec = importlib.util.spec_from_file_location(f"_description_{path.parent.name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return tuple(getattr(module, FORMATS))


def descriptions(root, tools=None):
    """Every Format of every description below `root` (the directory that
    holds `bitqan`): each module `format.py` in a package directly below
    `bitqan/`, the library's own excepted; and with `tools`, a directory
    of the host's tools, each module `format.py` in a tool's directory
    directly below it (a structure a tool stores, zesdr-play's spectra).
    Sorted by name, each laid out and checked, and checked together: a
    format's name is used once; a registry entry other than `none` is
    named by exactly one format; no two generated C names fall together.
    Raises ValueError."""
    # Every description, found by its place.
    paths = [path for path in sorted(Path(root, "bitqan").glob(f"*/{DESCRIPTION}"))
             if path.parent.name != LIBRARY]
    if tools is not None:
        paths += sorted(Path(tools).glob(f"*/{DESCRIPTION}"))
    formats = [f for path in paths for f in _load(path)]
    formats.sort(key=lambda f: f.name)

    # Each one laid out; the names of all formats once.
    layouts = [layout(f) for f in formats]
    names = [f.name for f in formats]
    if len(set(names)) != len(names):
        raise ValueError("descriptions: two formats of one name")

    # Each registry entry other than `none` named by one format.
    named = [t for f in formats for t in f.types]
    for _, entry, _ in packet_types.TYPES:
        if entry != "none" and named.count(entry) != 1:
            raise ValueError(f"descriptions: the type {entry!r} is named by "
                             f"{named.count(entry)} formats, not one")

    # No two generated C names fall together, the registry's among them.
    generated = [f"PACKET_TYPE_{entry.upper()}" for _, entry, _ in packet_types.TYPES]
    generated.append("packet_type")
    for lay in layouts:
        generated += c_names(lay)
    if len(set(generated)) != len(generated):
        twice = sorted({name for name in generated if generated.count(name) > 1})
        raise ValueError(f"descriptions: generated C names fall together: {twice}")
    return tuple(formats)


def _layout_data(lay):
    """A laid-out format as plain data for the digest: every name, number,
    width, kind and place; the meanings are left out."""
    def record(rec):
        """A record's data."""
        return {"name": rec.name, "size": rec.size, "fields": [
            [p.field.name, p.field.bits, p.field.kind, p.bit,
             [[v.name, v.number] for v in p.field.values]] for p in rec.places]}

    return {"name": lay.format.name, "types": lay.types, "header": record(lay.header),
            "elements": [record(e) for e in lay.elements],
            "constants": [[c.name, c.value] for c in lay.format.constants]}


def digest(formats):
    """The descriptions' version: the first DIGEST_DIGITS hexadecimal
    digits of the SHA-256 of the registry and every layout, written as
    JSON with sorted keys. It changes when a format's form or the registry
    does, and not with a format's meanings or a description's comments."""
    data = {"registry": [list(entry) for entry in packet_types.TYPES],
            "formats": [_layout_data(layout(f)) for f in sorted(formats, key=lambda f: f.name)]}
    text = json.dumps(data, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:DIGEST_DIGITS]
