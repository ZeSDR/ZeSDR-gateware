#
# Makefile: builds ZeSDR's gateware for a board and packs its release;
# installs the Ubuntu packages it needs and makes its Python environment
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
# The targets, all from the repository's root. A board's target builds for
# BOARD=<board>, or, without BOARD, for every board of boards/:
#
#   make                              the same as make release
#   make depend                       the Ubuntu packages the build needs that
#                                     are missing, installed with sudo apt
#   make venv                         the Python environment .venv
#   make release [BOARD=<board>]      the gateware built with Vivado and
#                                     packed: build/release/zesdr-gateware-
#                                     <board>-<VERSION>.tar.bz2, and its line
#                                     in SHA256SUMS
#   make release-headers [BOARD=<b>]  the same without Vivado and without the
#                                     bitstream, -headers.tar.bz2
#   make gateware [BOARD=<board>]     the gateware alone, with Vivado,
#                                     installed in build/<board>/gateware
#   make gateware-sources [BOARD=<b>] the same without Vivado: the sources,
#                                     the constraints and Vivado's script in
#                                     build/<board>/litex, every file software
#                                     takes in build/<board>/gateware, no
#                                     bitstream
#   make github_release [VERSION=<v>] every board's release of VERSION and
#                                     their SHA256SUMS published with gh as
#                                     the GitHub release v<VERSION>, whose
#                                     tag must be on GitHub already
#   make clean                        deletes build/
#
#   APT_FLAGS=-y                      apt's options for make depend: -y
#                                     installs without asking (the CI)
#   WITHOUT="NAME ..."                features left out (ARCH-131): the build
#                                     lands in build/<board>/without-<names>
#   SPECTRUM_FFT_SIZE=N               the spectrum engine's FFT of 2^N points
#   GATEWARE_SCRIPT=<script>          a script in zesdr.py's place that runs
#                                     its main() with more to it
#   ARGS="..."                        the options that script adds
#
# Vivado is found through LITEX_ENV_VIVADO, its installation's directory,
# from the environment or from the last `export LITEX_ENV_VIVADO=` line of
# ~/.bashrc, which is evaluated as the shell evaluates it: whatever the line
# holds runs.

# The Ubuntu packages: what the environment is made with, git for the
# packages pip takes from their repositories, bzip2 for the release, and
# gh, the GitHub CLI, with which a release is published.
PACKAGES := git make python3 python3-venv bzip2 gh

# dpkg-query tells the installed packages; empty on a computer without it.
DPKG_QUERY := $(shell command -v dpkg-query 2>/dev/null)
MISSING     = $(strip $(foreach p,$(PACKAGES),$(if $(filter installed,\
              $(shell dpkg-query -W -f='$${Status}\n' $(p) 2>/dev/null)),,$(p))))

VENV   ?= .venv
PYTHON := $(VENV)/bin/python

# The boards: every module of boards/ but its registry. A target that builds
# for a board builds for BOARD=<board>, one of them, or, without BOARD, for
# every board, one after the other.
BOARDS        := $(filter-out __init__,$(basename $(notdir $(wildcard boards/*.py))))
BOARD_TARGETS := gateware gateware-sources release release-headers
ifneq ($(BOARD),)
ifeq ($(and $(filter 1,$(words $(BOARD))),$(filter $(BOARDS),$(BOARD))),)
$(error BOARD=$(BOARD): not a board; one of: $(BOARDS))
endif
endif
BOARD_BUILD := build/$(BOARD)

# A build without features is one of its own, in the directory the script
# names (--directory), with the names left out in the script's order
# (WITHOUT_LINE; empty for the full build). Not asked of the script for the
# targets that need no board's build (NO_BOARD_TARGETS), so that make venv
# runs before the environment exists.
NO_BOARD_TARGETS := depend venv clean github_release
ifneq ($(strip $(WITHOUT)),)
ifneq ($(and $(BOARD),$(filter-out $(NO_BOARD_TARGETS),$(or $(MAKECMDGOALS),all))),)
WITHOUT_BUILD := $(shell $(PYTHON) zesdr.py --platform $(BOARD) $(addprefix --without ,$(WITHOUT)) --directory)
ifeq ($(WITHOUT_BUILD),)
$(error WITHOUT="$(WITHOUT)": not features of the gateware, or no environment (make venv))
endif
BOARD_BUILD  := $(firstword $(WITHOUT_BUILD))
WITHOUT_LINE := $(wordlist 2,$(words $(WITHOUT_BUILD)),$(WITHOUT_BUILD))
endif
endif

# The version of this checkout: its tag (without the v) and the commits
# since, else the commit itself; -dirty with changes not committed.
VERSION := $(shell git describe --tags --always --abbrev=4 --dirty 2>/dev/null | sed s/^v//)
ifeq ($(VERSION),)
    VERSION := unknown
endif

# LiteX finds Vivado through LITEX_ENV_VIVADO; without it in the
# environment, the value of ~/.bashrc's last export line, expanded as the
# user's shell would.
ifeq ($(origin LITEX_ENV_VIVADO),undefined)
LITEX_ENV_VIVADO := $(shell eval echo $$(sed -n 's/^export LITEX_ENV_VIVADO=//p' $(HOME)/.bashrc 2>/dev/null | tail -n 1))
endif
export LITEX_ENV_VIVADO

# Vivado 2025.2 does not recognise Ubuntu 26.04 and then fails to find the
# ncurses 5 library it bundles for older releases: that directory is put on
# the library path for the Vivado targets' own recipes only.
ifneq ($(strip $(LITEX_ENV_VIVADO)),)
gateware gateware-sources: private export LD_LIBRARY_PATH := $(LITEX_ENV_VIVADO)/lib/lnx64.o/Ubuntu/24$(if $(LD_LIBRARY_PATH),:$(LD_LIBRARY_PATH))
endif

# The script and its options. GATEWARE_SCRIPT may name another script that
# runs this one's main() with more to it.
GATEWARE_SCRIPT ?= ./zesdr.py
GATEWARE_ARGS    = --platform $(BOARD) --version "$(VERSION)" \
                   $(if $(SPECTRUM_FFT_SIZE),--spectrum-fft-size $(SPECTRUM_FFT_SIZE)) \
                   $(addprefix --without ,$(WITHOUT)) $(ARGS)
LITEX_BUILD      = $(BOARD_BUILD)/litex
EXPORT           = $(LITEX_BUILD)/export
# The build's files are named by the platform's NAME: the board's name
# with _platform.
VIVADO_BUILD     = $(LITEX_BUILD)/gateware/$(BOARD)_platform
GATEWARE_OUT     = $(BOARD_BUILD)/gateware
GATEWARE_NEW     = $(GATEWARE_OUT).new
RELEASE_DIR      = build/release
RELEASE_NAME     = zesdr-gateware-$(BOARD)$(if $(WITHOUT_LINE),-$(notdir $(BOARD_BUILD)))-$$(cat $(GATEWARE_OUT)/VERSION)

# The plain-Python modules the release carries in python/: the formats'
# generator and the plain-data descriptions it reads, on Python's standard
# library alone, and the packets' modules software reads the packets with,
# with what they import (numpy beside the standard library); each package's
# __init__.py with them, and no other package's.
PYTHON_FILES := formats.py bitqan/__init__.py $(wildcard bitqan/*/format.py) \
                bitqan/common/format.py bitqan/common/format_reader.py bitqan/common/generated.py \
                bitqan/common/packet_types.py bitqan/common/shared_constants.py \
                bitqan/slots/roles.py bitqan/net/limits.py bitqan/rfic/profiles.py \
                bitqan/downmix/packets.py bitqan/downmix/model.py bitqan/dsp/fixed.py \
                bitqan/iqstream/packets.py bitqan/rfic/sequence.py bitqan/spectrum_engine/packets.py
PYTHON_TREE  := $(sort $(PYTHON_FILES) \
                $(addsuffix __init__.py,$(filter bitqan/%/,$(dir $(PYTHON_FILES)))))

.DEFAULT_GOAL := all
.PHONY: all depend venv gateware gateware-sources release release-headers pack github_release clean

# The default: the release of every board, or of BOARD's alone.
all: release

# The GitHub release v<VERSION>: every board's tarball of VERSION from
# build/release, with a SHA256SUMS of their lines alone, published with gh
# on the repository gh takes from this checkout. Refused before anything is
# published: a VERSION whose tag v<VERSION> GitHub does not have (a release
# is made from a pushed tag, never from one gh would make), a board without
# its tarball, gh not logged in, a release of that tag that exists already,
# which is never replaced, and a tarball whose hash is not its line's.
GITHUB_RELEASE_DIR = $(RELEASE_DIR)/github/v$(VERSION)
GITHUB_RELEASE_SUMS = $(GITHUB_RELEASE_DIR)/SHA256SUMS
github_release:
	@git ls-remote --exit-code --tags origin refs/tags/v$(VERSION) > /dev/null || \
	    { echo "no tag v$(VERSION) on GitHub: push it first, or name another VERSION=" >&2; exit 1; }
	@for board in $(BOARDS); do \
	    test -f $(RELEASE_DIR)/zesdr-gateware-$$board-$(VERSION).tar.bz2 || \
	        { echo "no $(RELEASE_DIR)/zesdr-gateware-$$board-$(VERSION).tar.bz2: make release VERSION=$(VERSION)" >&2; exit 1; }; \
	done
	@gh auth status > /dev/null 2>&1 || { echo "gh is not logged in to GitHub: gh auth login" >&2; exit 1; }
	@! gh release view v$(VERSION) > /dev/null 2>&1 || \
	    { echo "the GitHub release v$(VERSION) exists already: nothing published" >&2; exit 1; }
	mkdir -p $(GITHUB_RELEASE_DIR)
	grep -E ' zesdr-gateware-[a-z0-9_-]+-$(subst .,\.,$(VERSION))\.tar\.bz2$$' $(RELEASE_DIR)/SHA256SUMS \
	    > $(GITHUB_RELEASE_SUMS)
	cd $(RELEASE_DIR) && sha256sum -c --quiet $(abspath $(GITHUB_RELEASE_SUMS))
	gh release create v$(VERSION) --verify-tag --title "ZeSDR-gateware $(VERSION)" \
	    --notes "The gateware's release $(VERSION): a tarball per board, with its bitstream, and their SHA256SUMS." \
	    $$(sed 's|^[0-9a-f]*  |$(RELEASE_DIR)/|' $(GITHUB_RELEASE_SUMS)) $(GITHUB_RELEASE_SUMS)

# The missing packages, installed by apt as root for the person who runs it:
# sudo asks for their password. Nothing to do when every one is installed.
depend:
	$(if $(DPKG_QUERY),$(if $(MISSING),sudo apt install --no-install-recommends $(APT_FLAGS) $(MISSING),@echo "every Ubuntu package the build needs is installed" >&2),@echo "no dpkg-query: install these packages by hand: $(PACKAGES)" >&2; exit 1)

# The environment, brought up to date with requirements.txt by its own pip:
# by make venv, and made when missing for the board's targets, which no
# other target refreshes.
$(VENV) venv:
	test -d $(VENV) || python3 -m venv $(VENV)
	$(VENV)/bin/pip install -q -r requirements.txt
	touch $(VENV)

# A note when the requirements changed since the environment was made.
ifneq ($(wildcard $(VENV)),)
ifneq ($(shell test requirements.txt -nt $(VENV) && echo newer),)
$(warning requirements.txt changed since $(VENV) was made: 'make venv' updates it)
endif
endif

# The tree of what software takes from a build, one directory per language,
# put together in gateware.new and then put in the place of the installed
# tree whole, so that no file of an earlier build stays beside it; VERSION
# is written last. $(1): the bitstream's directory too, with Vivado.
define install_tree
	rm -rf $(GATEWARE_NEW)
	mkdir -p $(addprefix $(GATEWARE_NEW)/,c/formats go/regs python devicetree registers/docs)
	$(if $(1),install -D -m 644 $(VIVADO_BUILD).bit $(GATEWARE_NEW)/bitstream/zesdr.bit)
	$(if $(1),install -m 644 $$(find $(LITEX_BUILD)/gateware -path '*/ip/Zynq/ps7_init.tcl' | head -n 1) $(GATEWARE_NEW)/bitstream/ps7_init.tcl)
	cp $(EXPORT)/include/system.h $(EXPORT)/include/generated/*.h $(GATEWARE_NEW)/c/
	$(PYTHON) formats.py c $(GATEWARE_NEW)/c/formats
	$(PYTHON) formats.py constants c $(GATEWARE_NEW)/c/zesdr_constants.h
	install -m 644 $(EXPORT)/csr.go $(GATEWARE_NEW)/go/regs/
	$(PYTHON) formats.py python $(GATEWARE_NEW)/python/zesdr_formats.py
	$(PYTHON) formats.py constants python $(GATEWARE_NEW)/python/zesdr_constants.py
	install -m 644 $(EXPORT)/zesdr-csr.dtsi $(GATEWARE_NEW)/devicetree/
	install -m 644 $(EXPORT)/csr.csv $(EXPORT)/csr.json $(GATEWARE_NEW)/registers/
	cp -R $(EXPORT)/registers/. $(GATEWARE_NEW)/registers/docs/
	tar -cf - $(PYTHON_TREE) | tar -xf - -C $(GATEWARE_NEW)/python
	echo $(BOARD) > $(GATEWARE_NEW)/BOARD
	echo $(WITHOUT_LINE) > $(GATEWARE_NEW)/WITHOUT
	echo $(VERSION) > $(GATEWARE_NEW)/VERSION
	rm -rf $(GATEWARE_OUT)
	mv $(GATEWARE_NEW) $(GATEWARE_OUT)
endef

ifeq ($(BOARD),)
# Without BOARD, a board's target runs for each board in turn, and stops at
# the first that fails.
$(BOARD_TARGETS):
	@for board in $(BOARDS); do \
	    $(MAKE) --no-print-directory $@ BOARD=$$board || exit 1; \
	done
else
# The gateware: the script makes the design for the board and runs Vivado in
# build/<board>/litex; the tree is installed in build/<board>/gateware.
gateware: | $(VENV)
	$(PYTHON) $(GATEWARE_SCRIPT) --build $(GATEWARE_ARGS)
	$(call install_tree,bitstream)

# The same without Vivado: no bitstream, every file software takes.
gateware-sources: | $(VENV)
	$(PYTHON) $(GATEWARE_SCRIPT) $(GATEWARE_ARGS)
	$(call install_tree,)

# The release: the gateware built with Vivado and packed, its name on
# standard output.
release: gateware
	$(MAKE) --no-print-directory pack PACK_NAME=$(RELEASE_NAME)

# The release without the bitstream, from the sources alone.
release-headers: gateware-sources
	$(MAKE) --no-print-directory pack PACK_NAME=$(RELEASE_NAME)-headers

# The tarball of the installed tree, below a directory of its own name, and
# its line in SHA256SUMS, which keeps the other tarballs' lines: the last
# step of release and release-headers, which name it, refused by itself.
pack:
	@test -n "$(PACK_NAME)" || \
	    { echo "pack is a step of release and release-headers: make release" >&2; exit 1; }
	@newer=$$(find $(GATEWARE_OUT) -type f -newer $(GATEWARE_OUT)/VERSION | head -n 1); test -z "$$newer" || \
	    { echo "$$newer is newer than $(GATEWARE_OUT)/VERSION: build the gateware again" >&2; exit 1; }
	mkdir -p $(RELEASE_DIR)
	tar -cjf $(RELEASE_DIR)/$(PACK_NAME).tar.bz2 --transform 's|^\.|$(PACK_NAME)|' -C $(GATEWARE_OUT) . || \
	    { rm -f $(RELEASE_DIR)/$(PACK_NAME).tar.bz2; exit 1; }
	cd $(RELEASE_DIR) && { grep -v " $(PACK_NAME).tar.bz2$$" SHA256SUMS 2>/dev/null; \
	    sha256sum $(PACK_NAME).tar.bz2; } > SHA256SUMS.new && mv SHA256SUMS.new SHA256SUMS
	@echo $(RELEASE_DIR)/$(PACK_NAME).tar.bz2
endif

clean:
	rm -rf build
