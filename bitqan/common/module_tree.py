#
# module_tree.py: Migen's tree of modules, read and joined in one place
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
#
# The library's module_tree: the one file that reads Migen's internals,
# `_submodules` (a module's children) and `_fragment` (its statements, specials
# and clock domains). Migen has no public reader of them: get_fragment()
# finalises a module and runs once only, while a parent's finalize() runs it on
# every child, so a finalised module's statements are read only here
# (CODE-004). A change of Migen's or LiteX's version is checked in this file
# alone; a check in the tests refuses both names everywhere else.


def children(module):
    """A module's submodules with the names of their places, in the order
    they were added: an anonymous one by its class and its position.

    module: a Migen module. Yields (name, child)."""
    for index, (name, child) in enumerate(module._submodules):
        yield name or f"{type(child).__name__}{index}", child


def place(prefix, name):
    """A place's dotted name below `prefix`; `prefix` itself for an empty
    name, `name` for an empty prefix.

    Returns the name."""
    return f"{prefix}.{name}" if prefix and name else prefix or name


def fragment(module):
    """A module's fragment, finalised or not: its `comb`, `sync`,
    `specials` and `clock_domains`; once finalised, its children's merged
    into it.

    module: a Migen module. Returns Migen's fragment, not a copy."""
    return module._fragment


def specials(module):
    """A module's specials: memories, instances, synchronisers.

    module: a Migen module. Returns the set, not a copy."""
    return fragment(module).specials


def clock_domains(module):
    """A module's clock domains.

    module: a Migen module. Returns the list, not a copy."""
    return fragment(module).clock_domains


def drop_domain(module, cd):
    """Takes a clock domain out of a module, with every special clocked by
    it: a domain an upstream class makes that the design leaves with
    nothing to clock.

    module: the Migen module, not finalised. cd: its ClockDomain."""
    found = fragment(module)
    found.clock_domains.remove(cd)
    found.specials = {s for s in found.specials if getattr(s, "cd", None) is not cd}


def add_child(module, name, child):
    """Adds a submodule under a name without making it an attribute: one
    entry of Migen's list of children (LiteX's banks of
    registers walk a SoC's attributes).

    module: the parent, not finalised. name: the child's place.
    child: the Migen module."""
    module._submodules.append((name, child))
