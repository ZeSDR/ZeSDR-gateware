#
# shared_constants.py: the constants the radio server and its clients share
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
# The one description of the constants that zesdr-server, its command
# line, its Python client and zesdr-play share and that are no packet
# format (ARCH-098): where the server binds and a client connects by
# default and the environment's variables that move them, the time
# servers' among them (ARCH-101), and a client's token's (ARCH-106); the
# two figures at which a client checks the network; and the session's
# figures that the server keeps and a client follows, the heartbeat and
# the holder's loss (ARCH-107), a message's sizes and the guards' limits
# (ARCH-114); the highest rate a WAV file of the IQ stream states, which
# the server and the command line take; and what both clients, the
# Python library and zesdr-play, do alike: the slots they point at
# themselves and the ports those take on the board, the band plan's
# numbers, and the gateware's largest SDR MTU, which the network checks
# name; the named bands are files a user extends (ARCH-120), not
# constants. Plain data, beside the formats' registry, that
# imports nothing but plain data too, the one source of each number it
# takes: the slots' roles (bitqan/slots/roles.py) and the network path's
# ceilings (bitqan/net/limits.py) and the chip's fast-lock profiles
# (bitqan/rfic/profiles.py) and the IQ packet's channels
# (bitqan/iqstream/format.py); the generator, formats.py, writes it for
# Go (internal/config), Python (zesdr_client) and C++ (zesdr-play), so
# that a figure has one source and the tools warn at the same one.

from bitqan.iqstream.format import IQ
from bitqan.net.limits import NET_SDR_PACKET_MAX
from bitqan.rfic.profiles import RFIC_BAND_BITS
from bitqan.slots.roles import SLOT_DOWNMIX, SLOT_IQ, SLOT_SPECTRUM

# A slot's UDP port on the board, which a client binds it to: this base
# and the slot's number, one rule for every slot.
SHARED_BOARD_PORT_BASE = 5000

# A WAV file of the IQ stream: an IQ channel is two WAV channels, I and Q,
# each sample of 16 bits; its frame at its most holds the IQ packet's
# channels.
SHARED_WAV_PARTS = 2
SHARED_WAV_SAMPLE_SIZE = 2
SHARED_WAV_FRAME_SIZE = IQ.constant_values()["channels_max"] * SHARED_WAV_PARTS * SHARED_WAV_SAMPLE_SIZE

# The constants: (name, value, meaning). A value is an int or a str; a
# size in bytes ends in `_size`.
CONSTANTS = (
    ("address_variable", "ZESDR_ADDRESS",
     "The environment's variable of the server's address and the client's: a Unix socket's "
     "path when it has a /, else HOST:PORT of the TLS WebSocket, or a bare HOST, port 443."),
    ("token_variable", "ZESDR_TOKEN",
     "The environment's variable of a client's bearer token, as zesdr-credential token mint printed "
     "it: a client logs in with it in place of its key (ARCH-106)."),
    ("ntp_variable", "ZESDR_NTP",
     "The environment's variable of the server's time servers, comma-separated, each HOST or "
     "HOST:PORT: the card's config.json sets it, else zesdr-launch from DHCP's."),
    ("default_ntp_server", "pool.ntp.org",
     "The server's time server where neither --ntp nor ZESDR_NTP names one (ARCH-112)."),
    ("default_socket", "/run/zesdr/server.sock",
     "The Unix socket on the board: the default address where it exists."),
    ("default_address", "localhost:443",
     "The client's default TLS WebSocket, its own machine, where there is no Unix socket."),
    ("default_server_address", ":443",
     "The server's default TLS WebSocket: every address of the board."),
    ("network_check_rate", 5_000_000,
     "Bytes a second of a stream above which a client checks the network before it starts."),
    ("socket_buffer_size", 64 << 20,
     "Bytes of a socket's buffer that a client asks for, and below which it warns."),
    ("heartbeat_interval_ms", 2000,
     "Milliseconds between two heartbeats, on every transport (ARCH-107)."),
    ("holder_lost_ms", 6000,
     "Milliseconds without a heartbeat after which the lease's holder is lost (ARCH-107)."),
    ("login_message_size", 4 << 10,
     "Bytes of a message at most before its connection has logged in (ARCH-114)."),
    ("message_size", 16 << 20,
     "Bytes of a message at most once its connection has logged in (ARCH-114)."),
    ("connections_per_address", 4,
     "Connections at most from one address: a computer on the network, or the board itself, "
     "whose Unix socket counts as one address (ARCH-114)."),
    ("connections_per_credential", 4,
     "Connections at most of one key or one token; the web password and the Unix socket's "
     "peers count per address alone (ARCH-114)."),
    ("send_queue_messages", 64,
     "Messages at most in a client's queue of what is sent to it; its events are dropped once "
     "it is half full (ARCH-114)."),
    ("requests_under_way", 32,
     "Requests at most that one client has under way, those waiting for the radio's worker "
     "among them; more are refused BUSY (ARCH-114)."),
    ("watcher_jobs", 64,
     "Watchers' requests and reads at most waiting for the radio's worker, of all clients; "
     "more are refused BUSY (ARCH-114)."),
    ("subscription_reads", 8,
     "Reads at most in one subscription, each named once (ARCH-114)."),
    ("jumbo_mtu", NET_SDR_PACKET_MAX,
     "The gateware's largest SDR MTU (bitqan/net's NET_SDR_PACKET_MAX), which no reply carries: "
     "the network checks' jumbo frames."),
    ("iq_slot", SLOT_IQ,
     "The IQ stream's slot, which a client points at itself for the stream (slot_ethernet)."),
    ("iq_board_port", SHARED_BOARD_PORT_BASE + SLOT_IQ,
     "The UDP port on the board that a client binds the IQ stream's slot to."),
    ("iq_wav_rate_max", 2**32 // SHARED_WAV_FRAME_SIZE - 1,
     "The highest rate in Hz a WAV file's header states, which wav's rate takes: its byte rate "
     "of two IQ channels, each I and Q of 16 bits, still fits the header's 32 bits."),
    ("spectrum_slot", SLOT_SPECTRUM,
     "The spectrum engine's slot, which a client points at itself for a scan."),
    ("spectrum_board_port", SHARED_BOARD_PORT_BASE + SLOT_SPECTRUM,
     "The UDP port on the board that a client binds the spectrum engine's slot to."),
    ("downmix_board_port", SHARED_BOARD_PORT_BASE + SLOT_DOWNMIX,
     "The UDP port on the board that a client binds the downmixers' slot to; the slot is "
     "downmix_get's."),
    ("radio_lo_min", 70_000_000,
     "The lowest LO in Hz a client takes and a band plan lays a band at: the AD9361's; the "
     "AD9363's narrower range is the server's to refuse."),
    ("radio_lo_max", 6_000_000_000,
     "The highest LO in Hz a client takes and a band plan lays a band at: the AD9361's."),
    ("band_plan_bands", 2**RFIC_BAND_BITS,
     "A scan's bands at most: the AD9361's receive fast-lock profiles."),
    ("band_plan_edge_divisor", 8,
     "A band plan's band leaves 1/8 of its bins out at each edge, where the chip's filters roll "
     "off, and keeps the middle 3/4."),
    ("band_plan_delay", 2048,
     "The samples a scan leaves out after each hop, a band plan's default: the LO's settling, "
     "33 us at 61.44 MSPS."),
    ("whole_hz_max", 2**53,
     "The largest whole number of Hz a setting or a band takes: the largest whole number a double "
     "holds exactly, which both clients' readers of the settings files check against (ARCH-121)."),
    ("gain_db_max", (2**31 - 1) // 1000,
     "A gain in dB a settings file takes, either sign: the most a request's milli-dB holds."),
    ("fingerprint_digits", 64,
     "A certificate's fingerprint, a SHA-256, in hex digits: a pin, and [server] fingerprint."),
    ("config_directory", ".config/zesdr",
     "The clients' directory below the home directory: the file of pins and the user's bands."),
    ("pins_file", "known_boards",
     "The file of pins in config_directory, which both clients read and write."),
    ("share_directory", "share/zesdr",
     "The shipped files' directory below the clients' prefix: the bands and the GNSS settings "
     "(ARCH-120)."),
    ("bands_file", "bands.toml",
     "The bands' file, shipped in share_directory and the user's in config_directory (ARCH-120)."),
    ("band_name_pattern", "[a-z0-9]+(-[a-z0-9]+)*",
     "A band's name: lower-case words or digits joined by -, as both readers match it whole."),
    ("band_depth_max", 64,
     "Bands named within bands, at most: the depth both readers walk to (ARCH-120)."),
)
