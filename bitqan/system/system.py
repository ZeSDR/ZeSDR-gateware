#
# system.py: the system: the SoC, the board, the register bus and the blocks
# joined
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
# The top level's System, for no board (ARCH-003): a LiteX SoCMini given the
# board's class, made in the order of ARCH-080: the SoC, the board as the
# submodule `board`, the controller, GP0's bridge as the master `ps`, the
# blocks, then every block's register blocks and the connections of the wiring.
# Its one logic is the register bus's place decode of the blocks'
# CounterBanks and the OR of their read data with the banks' (add_csr_bridge);
# the rest is connections. The bus has the one master ps (ARCH-050).
#
# It is given the features to build (ARCH-131): the register block `feature`
# says which, at place 2; a block of a feature left out is the library's
# Absent, made against its peers by the wiring's rows and joined by the same
# rows; the slots are given the slots whose user is built.
#
# The blocks are given as `blocks`, {attribute: the class or function that
# makes it}, by the script or a test: each is made with what the wiring's
# table names, by keyword, and none of them is imported here. A block is
# reached only through its interfaces (COMP-003), by its members: the
# wiring's streams and records under the
# interfaces' names, a slot user's `tx`, `rx` and `status`, the slots'
# `slot`, the data port's `domain`, `resets`, `slowest_clock_sys`,
# `ps_lines` and `delay_ready`.

from functools import reduce
from operator import or_

from migen import Cat

from litex.soc.integration.soc_core import SoCMini

from bitqan.common import module_tree
from bitqan.common.absent import (ABSENT_GIVES, ABSENT_MASTER, ABSENT_SINK, ABSENT_SOURCE,
                                  ABSENT_TAKES, Absent)
from bitqan.common.counter_bank import counter_banks
from bitqan.common.sys_clock import SYS_CLK_FREQ
from bitqan.slots.roles import SLOT_DOWNMIX, SLOT_IQ, SLOT_SPECTRUM
from bitqan.system import features as feature_table
from bitqan.system.banks import LiteXBanks
from bitqan.system.feature import FeatureRegisters
from bitqan.system.gp0 import GP0Bridge
from bitqan.system.places import (BUS_TIMEOUT, REGISTER_ADDRESS_BITS, REGISTER_BASE,
                                  REGISTER_PAGE_SIZE, REGISTER_PLACE_WORDS, REGISTER_PLACES,
                                  REGISTER_TOP_LEVEL, place_base)

# The identifier: the design's name, the board's, the source's version;
# its most characters, as LiteX takes it.
SYSTEM_NAME = "ZeSDR"
SYSTEM_IDENTIFIER_MAX = 255

# The eight fabric blocks, in the order they are made: the data port before
# the slots and its three users, which take its clock domain's name (the
# slots for the crossed set of the radio's slots, ARCH-122).
SYSTEM_BLOCKS = ("ethernet_port", "shared_path", "linux_mac", "data_port", "udp_slots",
                 "iq_stream", "spectrum_engine", "downmixers")


# The memory ports a block is given at its making, which Absent in its
# place drives instead: (row, block, its parameter, the port).
SYSTEM_PORTS = (
    (22, "iq_stream", "axi", lambda i: i.hp[2]),
)


def _memory(name, i):
    """The memory ports a block is given at its making, by its parameters'
    names, from SYSTEM_PORTS.

    name: the block. i: the BoardInterface. Returns {parameter: port}."""
    return {parameter: port(i) for _, owner, parameter, port in SYSTEM_PORTS if owner == name}


def _port(system):
    """The port's domain and the pair's reset levels, which the data port
    gives its three users (ARCH-084); it is made before them."""
    data_port = system.fabric["data_port"]
    return dict(cd_rfic=data_port.domain, resets=data_port.resets)


# What each block is made with, by the name of its own parameter: a
# function of the system, the BoardInterface and the FFT's size.
SYSTEM_GIVEN = {
    "ethernet_port": lambda system, i, n: dict(
        pads=i.pads["eth"], clock_pads=i.pads["eth_clocks"], sys_clk_freq=SYS_CLK_FREQ,
        speed_grade=i.speed_grade, delay_clk_freq=i.delay_clk_freq,
        delay_group=i.eth_delay_group, delay_ready=i.eth_delay_ready,
        phy_address=i.phy_address, setup_delay=i.setup_delay, rx_tap=i.rx_tap),
    "shared_path": lambda system, i, n: {},
    "linux_mac": lambda system, i, n: dict(axi_rx=i.hp[0], axi_tx=i.hp[1],
                                           sys_clk_freq=SYS_CLK_FREQ),
    "udp_slots": lambda system, i, n: dict(
        cd_rfic=system.fabric["data_port"].domain,
        slowest_clock_sys=system.fabric["data_port"].slowest_clock_sys,
        users=feature_table.users(system.features_built)),
    "data_port": lambda system, i, n: dict(
        pads=i.pads["ad9361_rfic"], amp_en=i.pads["tx_amp_en"], sys_clk_freq=SYS_CLK_FREQ,
        delay_clk_freq=i.delay_clk_freq, delay_group=i.rfic_delay_group),
    "iq_stream": lambda system, i, n: dict(
        ring_base=i.ring_base, ring_size=i.ring_size, sys_clk_freq=SYS_CLK_FREQ,
        slowest_clock_sys=system.fabric["data_port"].slowest_clock_sys,
        **_memory("iq_stream", i), **_port(system)),
    "spectrum_engine": lambda system, i, n: dict(n=n, **_port(system)),
    "downmixers": lambda system, i, n: _port(system),
}
SYSTEM_RADIO_USERS = ("iq_stream", "spectrum_engine", "downmixers")

# The wiring's streams, one source to one sink: (row, from block, to
# block, the interface's name on both).
SYSTEM_STREAMS = (
    (1, "ethernet_port", "shared_path", "wire_rx"),
    (2, "shared_path", "ethernet_port", "wire_tx"),
    (3, "shared_path", "linux_mac", "linux_rx"),
    (4, "linux_mac", "shared_path", "linux_tx"),
    (5, "shared_path", "udp_slots", "slots_rx"),
    (6, "udp_slots", "shared_path", "slots_tx"),
    (7, "shared_path", "udp_slots", "local_rx"),
    (8, "udp_slots", "linux_mac", "linux_local"),
    (13, "iq_stream", "data_port", "sample_tx"),
)

# The slots' users (rows 9 to 11): (row, slot, user, whether it receives).
SYSTEM_SLOTS = (
    (9, SLOT_IQ, "iq_stream", True),
    (10, SLOT_SPECTRUM, "spectrum_engine", False),
    (11, SLOT_DOWNMIX, "downmixers", False),
)

# The status records (rows 14 to 18 and 28): (row, owner, users, the
# record's name on all).
SYSTEM_RECORDS = (
    (14, "linux_mac", ("shared_path",), "station"),
    (15, "shared_path", ("udp_slots",), "identity"),
    (16, "udp_slots", ("shared_path",), "claims"),
    (17, "data_port", SYSTEM_RADIO_USERS, "mode"),
    (18, "spectrum_engine", ("data_port",), "band"),
    (28, "data_port", ("iq_stream",), "run"),
)


def absent_members(system, name, interface):
    """The members of Absent in the place of a block left out, by the rows
    of the wiring the block is an end of, each against its peer's member.

    system: the System, with the blocks before this one made.
    name: the left-out block. interface: the BoardInterface.
    Returns Absent's members, (name, role, peer)."""
    block = system.fabric
    members = []

    # The streams, rows 1 to 8 and 13; the samples, row 12.
    for _, source, sink, member in SYSTEM_STREAMS:
        if source == name:
            members.append((member, ABSENT_SOURCE, getattr(block[sink], member)))
        if sink == name:
            members.append((member, ABSENT_SINK, getattr(block[source], member)))
    if name in SYSTEM_RADIO_USERS:
        members.append(("sample_rx", ABSENT_SINK, block["data_port"].sample_rx))

    # The slot's interfaces, rows 9 to 11: its tx back, its rx, status and
    # status_rfic to the user.
    for _, number, user, receives in SYSTEM_SLOTS:
        if user == name:
            slot = block["udp_slots"].slot[number]
            members += [("tx", ABSENT_SOURCE, slot.tx), ("status", ABSENT_TAKES, slot.status),
                        ("status_rfic", ABSENT_TAKES, slot.status_rfic)]
            members += [("rx", ABSENT_SINK, slot.rx)] if receives else []

    # The status records, rows 14 to 18 and 28, given or read.
    for _, owner, users, record in SYSTEM_RECORDS:
        if owner == name:
            members.append((record, ABSENT_GIVES, getattr(block[users[0]], record)))
        if name in users:
            members.append((record, ABSENT_TAKES, getattr(block[owner], record)))

    # The memory port it would have been given, row 22.
    members += [(parameter, ABSENT_MASTER, port)
                for parameter, port in _memory(name, interface).items()]
    return members


def identifier(board_name, version):
    """The identifier's string.

    board_name: the board's name. version: the source's version, or ''.
    Returns the string; a ValueError where LiteX would refuse it."""
    text = " ".join(w for w in (SYSTEM_NAME, "on", board_name, version) if w)
    if len(text) > SYSTEM_IDENTIFIER_MAX or "," in text:
        raise ValueError(f"identifier {text!r}: at most {SYSTEM_IDENTIFIER_MAX} characters, "
                         "no comma")
    return text


def region_words(soc, name):
    """The bus words a finalised design's register region takes.

    soc: the design. name: the region's name. Returns the words."""
    for bank, csrs, _, _ in soc.csr_bankarray.banks:
        if bank == name:
            return sum((c.size + 31) // 32 for c in csrs)
    for memory, mem, _, _ in soc.csr_bankarray.srams:
        if memory == name:
            return mem.depth
    return 0


def place_problems(soc):
    """The register regions of a finalised design against REGISTER_PLACES,
    for what is built: each at its place and of 512 words at most; every
    block of the table whose design block is in the design has its region,
    but a register block of a feature left out, which has none
    (ARCH-131).

    soc: the finalised System. Returns the problems' descriptions."""
    regions = soc.csr.regions
    missing = feature_table.missing_register_blocks(soc.features_built)
    problems = [f"register block {n}: no place" for n in regions if n not in REGISTER_PLACES]
    problems += [f"register block {n}: at {r.origin:#x}, its place is {place_base(n):#x}"
                 for n, r in regions.items()
                 if n in REGISTER_PLACES and r.origin != place_base(n)]
    problems += [f"register block {n}: {region_words(soc, n)} words, a place holds "
                 f"{REGISTER_PLACE_WORDS}" for n in regions
                 if region_words(soc, n) > REGISTER_PLACE_WORDS]
    present = set(soc.fabric) | {REGISTER_TOP_LEVEL}
    problems += [f"register block {n}: missing" for n, (_, owner, _) in REGISTER_PLACES.items()
                 if owner in present and n not in regions and n not in missing]
    problems += [f"register block {n}: its feature is left out" for n in missing if n in regions]
    return problems


class System(SoCMini):
    """The SoC, the board, the register bus with its one master, every
    block at its place, the fabric blocks made and joined.

    Parameters:
        platform: the board's Platform: BOARD_NAME.
        board:    the board's class; made here as the submodule `board`,
                  given the platform; its `interface` is a BoardInterface.
        version:  the source's version, for the identifier.
        spectrum_fft_size: the spectrum engine's FFT of 2^N points.
        blocks:   {attribute: maker} of the fabric blocks of
                  SYSTEM_BLOCKS: all eight.
        features: the features to build, by name, every one of
                  features.FEATURES unless some are left out; a name no
                  feature has, or one given twice, is refused. A block
                  whose feature is left out is Absent, not made from its
                  maker.

    The blocks are its submodules under their names, reached through
    `fabric` alone: no block is an attribute, so that an attribute of the
    System is always a register block (LiteX's collection of registers
    reads its attributes), the spectrum engine's register block
    `spectrum_engine` among them, which has its block's name.

    Interfaces: none outside; the bus's one master `ps` (GP0Bridge),
    behind its WishboneStage; the registers' bridge with its register. Registers: ctrl (the
    controller: ctrl_scratch at word 0, ctrl_bus_errors at word 1),
    identifier_mem and feature (FeatureRegisters, place 2). Clock domain:
    sys.
    """

    def __init__(self, platform, board, version, spectrum_fft_size, blocks,
                 features=feature_table.FEATURE_NAMES):
        """Makes the system; the parameters are the class's."""
        if set(blocks) != set(SYSTEM_BLOCKS):
            raise ValueError(f"blocks: all of {SYSTEM_BLOCKS}")
        self.features_built = feature_table.named(features)
        absent = feature_table.absent_blocks(self.features_built)

        # 1. The SoC, every option written out (COMP-004), every register
        # block's place given before anything is added.
        self.csr_map = {name: place for name, (place, _, _) in REGISTER_PLACES.items()}
        SoCMini.__init__(self, platform, SYS_CLK_FREQ,
            cpu_type          = "None",
            bus_standard      = "wishbone",
            bus_data_width    = 32,
            bus_interconnect  = "shared",
            bus_timeout       = BUS_TIMEOUT,
            csr_data_width    = 32,
            csr_address_width = REGISTER_ADDRESS_BITS,
            csr_paging        = REGISTER_PAGE_SIZE,
            csr_ordering      = "little",
            with_ctrl         = False,
            ident             = identifier(platform.BOARD_NAME, version),
            ident_version     = False,
            with_uart         = False,
            with_timer        = False,
        )
        self.mem_map["csr"] = REGISTER_BASE
        self.fabric = {}
        self.handed = {}

        # 2. The board, a submodule, so that the PS finds the SoC.
        self.board = board(platform)
        interface = self.board.interface

        # 3. The controller without its reset register (ARCH-005): its
        # two registers from word 0 on (SCOPE-003); what the build has,
        # at place 2 in every build (ARCH-131).
        self.add_controller("ctrl", with_reset=False, with_scratch=True, with_errors=True)
        self.feature = FeatureRegisters(self.features_built)

        # 4. GP0's bridge, the master ps.
        self.gp0 = GP0Bridge(interface.gp0)
        self.bus.add_master(name="ps", master=self.gp0.bus)

        # 5. The blocks, each given what the wiring's table names, each a
        # child under its name and no attribute (module_tree.add_child),
        # so that LiteX's banks of registers find none of them. A block
        # left out is Absent against its peers, its maker not called.
        for name in SYSTEM_BLOCKS:
            if name in absent:
                self.fabric[name] = Absent(absent_members(self, name, interface))
            else:
                self.fabric[name] = blocks[name](**SYSTEM_GIVEN[name](self, interface,
                                                                      spectrum_fft_size))
            module_tree.add_child(self, name, self.fabric[name])

        # 6. The register blocks, then the connections.
        for name in SYSTEM_BLOCKS:
            self.take_register_blocks(self.fabric[name])
        self.connect(interface)

    def take_register_blocks(self, block):
        """A block's register blocks as attributes of the system, which
        gives their registers their prefix; each stays its block's
        submodule.

        block: the block. A ValueError for a name without a place."""
        for name, module in block.register_blocks.items():
            if name not in REGISTER_PLACES:
                raise ValueError(f"register block {name}: no place in REGISTER_PLACES")
            # Not a second submodule: a plain attribute, which LiteX's
            # collection of registers reads by its name; no block
            # is an attribute, so none has its name taken.
            object.__setattr__(self, name, module)
            self.handed[name] = module

    def connect(self, i):
        """The wiring's connections between the blocks, and to the board.

        i: the BoardInterface."""
        block = self.fabric
        # Rows 1 to 8 and 13: a stream whole, source to sink.
        for _, source, sink, name in SYSTEM_STREAMS:
            self.comb += getattr(block[source], name).connect(getattr(block[sink], name))

        # Rows 9 to 11: a slot's rx and status to its user, its tx back,
        # and its status_rfic, its set as the slots cross it into the
        # port's clock (ARCH-122); the user holds the slot's interfaces as
        # its own members.
        for _, number, user, receives in SYSTEM_SLOTS:
            slot, mine = block["udp_slots"].slot[number], block[user]
            self.comb += [mine.tx.connect(slot.tx), mine.status.eq(slot.status),
                          mine.status_rfic.eq(slot.status_rfic)]
            if receives:
                self.comb += slot.rx.connect(mine.rx)

        # Row 12: the samples from the data port's registers to the three
        # users, whose ready is the constant 1 (ARCH-008).
        sample = block["data_port"].sample_rx
        self.comb += sample.ready.eq(1)
        for user in SYSTEM_RADIO_USERS:
            self.comb += sample.connect(block[user].sample_rx, omit={"ready"})

        # Rows 14 to 18 and 28: each status record from its owner to its
        # users.
        for _, owner, users, name in SYSTEM_RECORDS:
            for user in users:
                self.comb += getattr(block[user], name).eq(getattr(block[owner], name))

        # Row 19: Linux's MAC's interrupt on IRQ_F2P[0], the other 15 tied
        # to 0.
        self.comb += i.irq.eq(Cat(block["linux_mac"].irq, 0))

        # Row 22 for a block left out: Absent's master on the memory port
        # the block would have been given, asking nothing.
        for _, owner, parameter, port in SYSTEM_PORTS:
            if isinstance(block[owner], Absent):
                self.comb += getattr(block[owner], parameter).connect(port(i))

        # Rows 25 and 27: the PS's lines, both ways, and the data port's
        # bank's delay reference ready (row 41, the board's crossing).
        port = block["data_port"]
        self.comb += [
            port.ps_lines.o.eq(i.ps_lines.o),
            i.ps_lines.i.eq(port.ps_lines.i),
            port.delay_ready.eq(i.rfic_delay_ready),
        ]

    def finalize(self):
        """LiteX's finalisation, with the registers of every handed-over
        register block named `<register block>_<register>` while LiteX
        builds the banks, and named as before afterwards.

        A bank's register makes its signals from the register's name when
        the bank is built, and a numbered family (`0_port`) cannot name a
        signal; with the prefix the signals are `slot_0_port_re` and the
        like. LiteX's files and the export name a register `<bank>_<name>`
        by themselves, so the name is given back: slot_0_port, once."""
        if self.finalized:
            return
        names = {csr: csr.name for module in self.handed.values()
                 for csr in module.get_csrs()}
        for (block, module) in self.handed.items():
            for csr in module.get_csrs():
                csr.name = f"{block}_{names[csr]}"
        SoCMini.finalize(self)
        for csr, name in names.items():
            csr.name = name

    def add_csr_bridge(self, name="csr", origin=None, **_):
        """LiteX's bridge into the registers, with its register
        (REG-002), and every block's CounterBank beside the banks: the
        bank is given the address within its place and `re` for a read of
        its place, and its read data is OR'ed into the bus's.

        name, origin: as LiteX's SoC calls it at its finalisation."""
        SoCMini.add_csr_bridge(self, name=name, origin=origin, with_register=True)
        bridge = getattr(self, f"{name}_bridge").csr

        # LiteX's banks behind a view of the bridge's bus, so that the
        # banks' and the counters' read data meet in one OR.
        banks = LiteXBanks(bridge)
        self.csr_banks_view = banks
        self.csr.masters[name] = banks.view
        place_bits = REGISTER_PLACE_WORDS.bit_length() - 1
        counters = [(place, bank) for block, (place, _, _) in REGISTER_PLACES.items()
                    for bank in counter_banks(getattr(self, block, None))]
        for place, bank in counters:
            self.comb += [
                bank.bus.adr.eq(bridge.adr[:place_bits]),
                bank.bus.re.eq(bridge.re & (bridge.adr[place_bits:] == place)),
            ]
        self.comb += bridge.dat_r.eq(reduce(or_, [banks.view.dat_r] +
                                            [bank.bus.dat_r for _, bank in counters]))
