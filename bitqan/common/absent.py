#
# absent.py: the place of a block, or of a module of a block, left out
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
# The library's Absent: what stands in the place of a block or a module a
# build leaves out (ARCH-131), its members tied off, so that its peers are
# joined to it as in every build. It learns each member's layout from the
# peer's member it stands opposite to, so it declares no layout and reads no
# block's package (IF-001). It holds no logic: no register, no crossing, no
# memory, no DSP.

from migen import Module, Record
from litex.soc.interconnect import stream
from litex.soc.interconnect.axi import AXIInterface

# The roles a member may have.
ABSENT_SOURCE = "source"        # A stream the block would send.
ABSENT_SINK = "sink"            # A stream the block would take.
ABSENT_GIVES = "gives"          # A status record the block would give.
ABSENT_TAKES = "takes"          # A status record the block would read.
ABSENT_MASTER = "master"        # An AXI port the block would drive.
ABSENT_ROLES = (ABSENT_SOURCE, ABSENT_SINK, ABSENT_GIVES, ABSENT_TAKES, ABSENT_MASTER)

# An AXI port's channels: those the master offers, and those it takes.
ABSENT_AXI_ASKS = ("aw", "w", "ar")
ABSENT_AXI_TAKES = ("b", "r")


def _fits(role, peer):
    """Whether a peer's member is of the kind a role stands opposite to:
    a stream's endpoint for a stream, a record that is no stream for a
    record, an AXI port for a master."""
    if role in (ABSENT_SOURCE, ABSENT_SINK):
        return isinstance(peer, stream.Endpoint)
    if role in (ABSENT_GIVES, ABSENT_TAKES):
        return isinstance(peer, Record) and not isinstance(peer, stream.Endpoint)
    return isinstance(peer, AXIInterface)


def _zero(record):
    """The statement that ties a record's bits to 0, as a list: empty for
    a record of no bits, which has nothing to drive and which Verilog
    cannot assign (an empty concatenation)."""
    bits = record.raw_bits()
    return [bits.eq(0)] if len(bits) else []


def _never_valid(endpoint):
    """The statements that tie off a stream it would send: never valid,
    its marks, payload and parameters 0; `ready` unread."""
    return ([endpoint.valid.eq(0), endpoint.first.eq(0), endpoint.last.eq(0)]
            + _zero(endpoint.payload) + _zero(endpoint.param))


def _like(role, peer):
    """A member of the same layout and kind as the peer's member.

    role: the member's role. peer: the peer's member.
    Returns the new member."""
    if role in (ABSENT_SOURCE, ABSENT_SINK):
        return stream.Endpoint(peer.description)
    if role in (ABSENT_GIVES, ABSENT_TAKES):
        return Record(peer.layout)
    return AXIInterface(data_width=peer.data_width, address_width=peer.address_width,
                        id_width=peer.id_width, version=peer.version,
                        clock_domain=peer.clock_domain)


class Absent(Module):
    """A block or a module left out, its members tied off.

    Parameters:
        members: each member the left-out block would have, as (name,
                 role, peer): the name its peers know it by, one of
                 ABSENT_ROLES, and the peer's member it stands opposite
                 to, whose layout and kind it takes. A name given twice,
                 a role not among them, or a peer whose kind does not fit
                 its role is a ValueError.

    Members, each an attribute under its name, as its role makes it:
        source  a stream.Endpoint never valid, its payload and parameters
                0; `ready` unread.
        sink    a stream.Endpoint whose `ready` is 1; the rest unread.
        gives   a Record of every field 0.
        takes   a Record, unread.
        master  an AXIInterface that asks nothing: `aw`, `w` and `ar`
                each as a source, `b` and `r` each as a sink.

    register_blocks and upstream_crossings are empty. No register, no
    memory, no crossing; its constants are in no clock domain.
    """

    def __init__(self, members):
        """Builds the members; the parameter is the class's."""
        self.register_blocks = {}
        self.upstream_crossings = []
        names = set()
        for name, role, peer in members:
            # Each member once, of a role the table has, against a peer
            # of the kind the role stands opposite to.
            if name in names:
                raise ValueError(f"Absent: the member {name} given twice")
            if role not in ABSENT_ROLES:
                raise ValueError(f"Absent: {name}'s role {role!r} is not one of {ABSENT_ROLES}")
            if not _fits(role, peer):
                raise ValueError(f"Absent: {name} as {role} against a {type(peer).__name__}")
            names.add(name)

            # The member, like its peer's, tied off as its role says.
            member = _like(role, peer)
            setattr(self, name, member)
            self.comb += self._tied(role, member)

    @staticmethod
    def _tied(role, member):
        """The statements that tie off a member of a role: a constant on
        everything it would drive, nothing on what it would read.

        role: the member's role. member: the member. Returns the list."""
        if role == ABSENT_SOURCE:
            return _never_valid(member)
        if role == ABSENT_SINK:
            return [member.ready.eq(1)]
        if role == ABSENT_GIVES:
            return _zero(member)
        if role == ABSENT_MASTER:
            return ([s for c in ABSENT_AXI_ASKS for s in _never_valid(getattr(member, c))] +
                    [getattr(member, c).ready.eq(1) for c in ABSENT_AXI_TAKES])
        return []
