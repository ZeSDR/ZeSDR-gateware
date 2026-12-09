#
# pipeline.py: what every stage of the spectrum engine's chain shares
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
# The stage rule of the chain, declared once (IF-001): the layouts between the
# stages and the helpers every stage is built with.
#
#   element(n, bits)  an element: `re`, `im` (signed), `pos`, its place
#                     in its frame
#   power(n)          a bin's power and its `pos`
#   value(n)          a bin's 16-bit value and its `pos`
#   clocked           a stage's sink and source joined by the rule: the
#                     sink never waits, the source's `valid` is the sink's
#                     a clock later, and the stage's enable is the sink's
#                     `valid`
#   delayed           a row of registers with the stage's enable
#   registered_read   a memory read with the clock through its output
#                     register, each with its own enable: the one read of
#                     a memory with its register (IF-002), for the chain
#                     and the downmixers' table alike
#   read_ahead        registered_read with the stage's enable
#
# A stage is clocked by its elements: every register, memory enable and
# DSP48 enable of it is on only in a clock in which its sink offers an
# element. Its latency is its ranks of registers; when the elements stop,
# the ranks keep what they hold until more come, so nothing is lost or
# repeated and the positions keep their order across a pause. No stream
# of the chain has a `ready` that is used: the sink drives it with the
# constant 1 (ARCH-008). No register of a stage has a reset but the
# one of its `valid` (RST-001). Every stage is written for one clock,
# `sys`, and renamed into the port's where it is used.

from migen import If, Signal
from litex.soc.interconnect.stream import EndpointDescription

from bitqan.dsp import fixed

# A memory is read for the position this many elements ahead: the read and
# its output register are two ranks, and the word is there with its
# element when the two elements before it had the two positions before.
DSP_READ_AHEAD = 2


def element(n, bits):
    """The layout of an element: `re` and `im`, `bits` each and signed;
    `pos`, its place in its frame, n bits."""
    return EndpointDescription([("re", (bits, True)), ("im", (bits, True)), ("pos", n)])


def power(n):
    """The layout of a bin's power: `power`, fixed.POWER_BITS unsigned;
    `pos`, n bits."""
    return EndpointDescription([("power", fixed.POWER_BITS), ("pos", n)])


def value(n):
    """The layout of a bin's value: `value`, fixed.VALUE_BITS; `pos`, n
    bits."""
    return EndpointDescription([("value", fixed.VALUE_BITS), ("pos", n)])


def clocked(module, sink, source):
    """Joins a stage's sink and source by the stage rule.

    module: the stage.
    sink, source: its endpoints.
    Returns the stage's enable: the sink's `valid`. The sink's `ready` is
    the constant 1, and the source's `valid` the sink's a clock later, the
    one register of the stage with a reset.
    """
    module.comb += sink.ready.eq(1)
    module.sync += source.valid.eq(sink.valid)
    return sink.valid


def delayed(module, value, count, enable):
    """`value` through a row of `count` registers without a reset, each
    loaded in a clock with `enable`.

    module: the stage the registers belong to.
    value:  the signal or expression to delay.
    count:  the registers of the row; 0 gives `value` itself.
    enable: the stage's enable.
    Returns the row's last register.
    """
    for _ in range(count):
        late = Signal.like(value, reset_less=True)
        module.sync += If(enable, late.eq(value))
        value = late
    return value


def registered_read(module, memory, address, read, take):
    """A memory read with the clock, through its output register: the
    block RAM's own when the build takes it in (IF-002, "Migen's
    Memory"). Neither is enabled in a clock without its enable (RES-002).

    module:  the module the port and the register belong to.
    memory:  the memory, a special of `module` or of a module above it.
    address: the word to read.
    read:    the read's enable: the memory's own register takes the word
             at `address`.
    take:    the output register's enable: it takes the word read.
    Returns the output register, without a reset (RST-001).
    """
    port = memory.get_port(has_re=True)
    module.specials += port
    out = Signal(memory.width, reset_less=True)
    module.comb += [port.adr.eq(address), port.re.eq(read)]
    module.sync += If(take, out.eq(port.dat_r))
    return out


def read_ahead(module, memory, address, enable):
    """A stage's read of its memory: registered_read() with the stage's
    enable for the read and the register.

    module, memory: as registered_read() takes them.
    address: the word to read, that of the position DSP_READ_AHEAD
             elements ahead.
    enable:  the stage's enable.
    Returns the output register: the word read, two clocks with `enable`
    after its address.
    """
    return registered_read(module, memory, address, enable, enable)
