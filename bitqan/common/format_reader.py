#
# format_reader.py: the Python reader of a packet format, by its description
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
# The Python reader of the library's Format (the software interface's "The
# Python reader"): bytes to values and back, by a description, for the host's
# tools and the tests (FMT-001). One rule for every record: its bytes are the
# little-endian image of one integer, the field at bit b in that integer's bits
# b upward (FMT-002). Where every field is 8, 16, 32 or 64 bits wide and starts
# at a byte, the members are built on a struct.Struct in little-endian order
# and a NumPy record type; a bit-packed record is computed by the rule. NumPy
# is imported inside the members that need it, so the reader itself needs
# Python's standard library alone.

import struct
from types import SimpleNamespace

from bitqan.common.format import RESERVED, layout

# The widths a whole-byte field may have, with their struct codes,
# unsigned and signed.
STRUCT_CODES = {8: ("B", "b"), 16: ("H", "h"), 32: ("I", "i"), 64: ("Q", "q")}


# The records' arithmetic: the one implementation, which the reader below
# calls and the generator (formats.py) writes into zesdr_formats.py as
# it stands here (RUNTIME), so that a program outside the repository reads
# the formats with the same code (ARCH-081). Each function takes a
# record's places as tuples (first bit, width, signed), one per field that
# is not reserved, in their order; each needs Python's standard library
# alone, and NumPy where it says so, imported inside.

def _range(bits, signed):
    """The values of a field: (the lowest, one above the highest)."""
    low = -(1 << (bits - 1)) if signed else 0
    return low, low + (1 << bits)


def _array_type(bits, signed):
    """The smallest NumPy integer type that holds a field."""
    import numpy
    width = next(width for width in (8, 16, 32, 64) if width >= bits)
    return numpy.dtype(f"{'int' if signed else 'uint'}{width}")


def _bits(values, bits):
    """An array of integers as unsigned 64-bit numbers cut to `bits`, a
    signed one in two's complement. Raises TypeError for an array of
    another kind."""
    import numpy
    values = numpy.asarray(values)
    if values.dtype.kind not in "iu":
        raise TypeError(f"an array of {values.dtype}, not of integers")
    wide = values.astype(numpy.int64).view(numpy.uint64) if values.dtype.kind == "i" else \
        values.astype(numpy.uint64)
    return wide & numpy.uint64((1 << bits) - 1)


def _record_pack(places, size, layout, values):
    """One record's bytes from its fields' values in their order. `layout`
    is the record's struct.Struct, or None for a bit-packed record. A
    count of values other than the fields' is a TypeError, a value outside
    its field a ValueError."""
    if len(values) != len(places):
        raise TypeError(f"{len(places)} values are needed, not {len(values)}")
    for (_, bits, signed), value in zip(places, values):
        low, high = _range(bits, signed)
        if not low <= value < high:
            raise ValueError(f"{value} does not fit a field of {bits} bits")
    if layout is not None:
        return layout.pack(*values)
    image = 0
    for (bit, bits, _), value in zip(places, values):
        image |= (value & ((1 << bits) - 1)) << bit
    return image.to_bytes(size, "little")


def _record_unpack(places, size, layout, data, offset):
    """One record's fields as a tuple in their order, a signed one
    sign-extended; None if `offset` is below 0 or fewer than `size` bytes
    are left at it."""
    if offset < 0 or len(data) - offset < size:
        return None
    if layout is not None:
        return layout.unpack_from(data, offset)
    image = int.from_bytes(data[offset:offset + size], "little")
    values = []
    for bit, bits, signed in places:
        value = image >> bit & ((1 << bits) - 1)
        if signed and value >> (bits - 1):
            value -= 1 << bits
        values.append(value)
    return tuple(values)


def _elements_pack(places, size, dtype, arrays):
    """Many records from NumPy arrays of integers of one length, one per
    field in their order, as bytes; a value is cut to its field's bits.
    `dtype` is the record's NumPy type, or None for a bit-packed record. A
    count of arrays other than the fields', or an array not of integers,
    is a TypeError; arrays of different lengths a ValueError."""
    import numpy
    if len(arrays) != len(places):
        raise TypeError(f"{len(places)} arrays are needed, not {len(arrays)}")
    cut = [_bits(array, bits) for array, (_, bits, _) in zip(arrays, places)]
    count = len(cut[0]) if cut else 0
    if any(len(value) != count for value in cut):
        raise ValueError("arrays of different lengths")

    # Whole bytes: the record type, field by field.
    if dtype is not None:
        out = numpy.zeros(count, dtype)
        for name, value in zip(dtype.names, cut):
            out[name] = value.astype(dtype[name])
        return out.tobytes()

    # Bit-packed: each byte from the fields that touch it.
    out = numpy.zeros((count, size), numpy.uint8)
    for (bit, bits, _), value in zip(places, cut):
        for byte in range(bit // 8, (bit + bits + 7) // 8):
            at = 8 * byte - bit
            part = value >> numpy.uint64(at) if at >= 0 else value << numpy.uint64(-at)
            out[:, byte] |= (part & numpy.uint64(0xff)).astype(numpy.uint8)
    return out.tobytes()


def _elements_unpack(places, size, dtype, data, offset, count):
    """Many records as a tuple of NumPy arrays, one per field in their
    order, each of the smallest integer type that holds it, signed for a
    signed field; all that fit if `count` is None."""
    import numpy
    if count is None:
        count = max(0, (len(data) - offset) // size)

    # Whole bytes: the record type.
    if dtype is not None:
        records = numpy.frombuffer(data, dtype, count, offset)
        return tuple(records[name].astype(_array_type(bits, signed))
                     for name, (_, bits, signed) in zip(dtype.names, places))

    # Bit-packed: each field joined from the bytes it touches, each byte
    # shifted to its place in the field, never by 64 bits or more (a field
    # of 64 bits that starts inside a byte touches nine).
    raw = numpy.frombuffer(data, numpy.uint8, count * size, offset)
    raw = raw.reshape(count, size).astype(numpy.uint64)
    values = []
    for bit, bits, signed in places:
        value = numpy.zeros(count, numpy.uint64)
        for byte in range(bit // 8, (bit + bits + 7) // 8):
            at = 8 * byte - bit
            value |= raw[:, byte] << numpy.uint64(at) if at >= 0 else \
                raw[:, byte] >> numpy.uint64(-at)
        value &= numpy.uint64((1 << bits) - 1)
        if signed:
            negative = (value >> numpy.uint64(bits - 1)) != 0
            value = value | numpy.where(negative, ~numpy.uint64((1 << bits) - 1), numpy.uint64(0))
            value = value.view(numpy.int64)
        values.append(value.astype(_array_type(bits, signed)))
    return tuple(values)


# The functions above, in their order, as the generator writes them.
RUNTIME = (_range, _array_type, _bits, _record_pack, _record_unpack, _elements_pack,
           _elements_unpack)


class RecordReader:
    """Packs and unpacks one record (the header or an element) by its
    layout, through the functions above.

    Members: `size` (bytes), `names` (its fields in their order, without
    `reserved`), `places` (theirs), `aligned` (every field whole bytes),
    `struct` and `dtype` (what the members are built on: for a bit-packed
    record, its bytes as one item), `pack()`, `unpack()`, `pack_array()`,
    `unpack_array()`.

    record: a laid-out Record of format.py.
    """

    def __init__(self, record):
        """Builds the reader of `record`, the class's argument."""
        self.record = record
        self.size = record.size
        self.places = [p for p in record.places if p.field.kind != RESERVED]
        self.names = [p.field.name for p in self.places]
        self.aligned = all(p.field.bits in STRUCT_CODES and p.shift == 0 for p in record.places)
        self.struct = struct.Struct("<" + "".join(self._code(p.field) for p in record.places)
                                    if self.aligned else f"<{self.size}s")
        self.bit_places = tuple((p.bit, p.field.bits, p.field.kind == "int") for p in self.places)

    @staticmethod
    def _code(field):
        """A whole-byte field's struct code; a reserved one is padding."""
        if field.kind == RESERVED:
            return f"{field.bits // 8}x"
        return STRUCT_CODES[field.bits][field.kind == "int"]

    @property
    def dtype(self):
        """The record's NumPy record type: a little-endian field per name at
        its offset, or for a bit-packed record the one field `bytes`."""
        import numpy
        if not self.aligned:
            return numpy.dtype([("bytes", "u1", (self.size,))])
        return numpy.dtype({"names": self.names,
                            "formats": [f"<{'i' if p.field.kind == 'int' else 'u'}{p.field.bits // 8}"
                                        for p in self.places],
                            "offsets": [p.byte for p in self.places], "itemsize": self.size})

    def _in_order(self, given, zero):
        """The values or arrays `given` by name in the fields' order, a
        field not given `zero`; a name the record lacks is a TypeError."""
        unknown = set(given) - set(self.names)
        if unknown:
            raise TypeError(f"{self.record.name}: no field {sorted(unknown)}")
        return [given[name] if name in given else zero for name in self.names]

    def pack(self, **values):
        """The record's bytes from its fields' values; a field not given,
        and every reserved one, is 0. A name the record lacks is a
        TypeError, a value outside its field a ValueError."""
        return _record_pack(self.bit_places, self.size, self.struct if self.aligned else None,
                            self._in_order(values, 0))

    def unpack(self, data, offset=0):
        """The fields as a dictionary, without `reserved`; None if `offset`
        is below 0 or fewer than `size` bytes are left at it. A field of the
        kind `int` is sign-extended."""
        values = _record_unpack(self.bit_places, self.size, self.struct if self.aligned else None,
                                data, offset)
        return None if values is None else dict(zip(self.names, values))

    def pack_array(self, **arrays):
        """Many records from NumPy arrays of one length, as bytes; a value
        is cut to its field's bits, a field not given is 0. A name the
        record lacks, or an array that is not of integers, is a TypeError;
        arrays of different lengths are a ValueError."""
        import numpy
        lengths = {len(numpy.asarray(a)) for a in arrays.values()}
        zero = numpy.zeros(lengths.pop() if len(lengths) == 1 else 0, numpy.uint8)
        return _elements_pack(self.bit_places, self.size, self.dtype if self.aligned else None,
                              self._in_order(arrays, zero))

    def unpack_array(self, data, offset=0, count=None):
        """Many records: a dictionary of NumPy arrays, each of the smallest
        integer type that holds its field, signed for the kind `int`; all
        records that fit when `count` is None."""
        values = _elements_unpack(self.bit_places, self.size, self.dtype if self.aligned else None,
                                  data, offset, count)
        return dict(zip(self.names, values))


def reader(format):
    """The reader of a format, after its layout's checks: `header`, one
    RecordReader per element by its name, `types` (by name, as numbers),
    `constants` (by name) and `values` (per field with named values, those
    by name: `values.free_kb.more`)."""
    lay = layout(format)
    fields = [p.field for record in (lay.header, *lay.elements) for p in record.places]
    return SimpleNamespace(
        header=RecordReader(lay.header),
        **{record.name: RecordReader(record) for record in lay.elements},
        types=dict(lay.types),
        constants=format.constant_values(),
        values=SimpleNamespace(**{f.name: SimpleNamespace(**{v.name: v.number for v in f.values})
                                  for f in fields if f.values}),
    )
