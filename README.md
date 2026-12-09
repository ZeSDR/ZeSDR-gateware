<p align="center">
  <a href="docs/images/branding/zesdr-logo.svg"><img alt="ZeSDR: Zero Ethernet Samples Dropped, Really." src="docs/images/branding/zesdr-logo.svg" height="110"></a>
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <a href="docs/images/branding/litex-sdr-logo.svg"><img alt="LiteX SDR" src="docs/images/branding/litex-sdr-logo.svg" height="110"></a>
</p>

# ZeSDR's gateware

[![CI](https://github.com/ZeSDR/ZeSDR-gateware/actions/workflows/release.yml/badge.svg)](https://github.com/ZeSDR/ZeSDR-gateware/actions/workflows/release.yml)

The FPGA design of [ZeSDR](https://zesdr.org), a software-defined radio on a
Zynq-7020 with an AD9361, for two boards: the MicroPhase AntSDR E200 and OpenSourceSDRLab's
PlutoSky R2. It is written in Python with [Migen](https://git.m-labs.hk/M-Labs/migen) and
[LiteX](https://github.com/enjoy-digital/litex), and built with AMD's Vivado.

## The design

[![The network fabric in the gateware](docs/images/architecture/network-fabric.png)](docs/images/architecture/network-fabric.png?raw=true)

The board moves samples between the radio chip and a gigabit network; the signal processing
runs on a computer. The gateware drives the Ethernet port itself and shares it between Linux on
the Zynq's processor and the radio's streams:

- **Linux keeps the board's one network identity.** It sees an ordinary network card, served
  by the kernel's own driver, and controls the radio over it.
- **The radio's streams bypass the processor.** UDP slots, one per stream, turn samples into
  packets and back in the fabric, so that a stream gets the link's full rate however busy
  Linux is.
- **Every sample has its time.** Received packets carry the instant of their first sample,
  and transmit is timed to the instant a packet names.
- **Two things are computed on the board:** spectra of a wide band, stepped through up to
  eight bands, and four narrow bands mixed down out of the received one.
- **Nothing is lost unseen.** Every way a frame or a sample can be dropped has a counter.

The design is ten blocks, each one job in one package of `bitqan/`, built from one library of
components (`bitqan/common`) and joined by registered streams with named layouts. What a block
does for a board is in that board's module of `boards/`; what the Zynq-7000 family shares is in
`arch/zynq7000`. A build may leave out the IQ stream, the spectrum engine, the downmixers and
the UDP slots' test stream; the gateware tells software what it has.

Software takes everything it needs from the build: the register map, as C headers, a Go
package, a device tree fragment and tables, and the packet formats and shared constants, as C
headers and Python, all generated from one description each.

## Building

On Ubuntu, from the repository's root. The Ubuntu packages the build needs that are missing,
installed with `sudo apt`, and the Python environment, `.venv`, with LiteX:

```sh
make depend
make venv
```

`make depend APT_FLAGS=-y` has apt install without asking.

Vivado is found through `LITEX_ENV_VIVADO`, its installation's directory, taken from the
environment or from `~/.bashrc`:

```sh
export LITEX_ENV_VIVADO=$HOME/Xilinx/2025.2/Vivado
```

Then `make` builds the release of every board, `antsdr_e200` and `plutosky_r2`: the gateware
with Vivado, packed as `build/release/zesdr-gateware-<board>-<version>.tar.bz2`, with its line
in `build/release/SHA256SUMS`. `BOARD` names one board, whose release alone is built.

```sh
make                                          # every board's release
make BOARD=antsdr_e200                        # the AntSDR E200's release alone
make BOARD=plutosky_r2 WITHOUT="spectrum_engine downmixers"   # features left out
make BOARD=antsdr_e200 SPECTRUM_FFT_SIZE=11   # the spectrum engine's FFT of 2^11 points
make gateware BOARD=antsdr_e200               # the gateware in build/antsdr_e200/gateware, unpacked
make gateware-sources BOARD=antsdr_e200       # without Vivado: no bitstream, unpacked
make release-headers BOARD=antsdr_e200        # without Vivado: packed, -headers.tar.bz2
make clean                                    # deletes build/
```

`gateware-sources` writes the design's sources, its constraints and Vivado's script into
`build/<board>/litex`, and every file software takes into `build/<board>/gateware`, as
`gateware` does; `release-headers` packs that tree without the bitstream. `GATEWARE_SCRIPT`
names another script in the place of `zesdr.py`, one that runs `zesdr.py`'s `main()` with more
to it, and `ARGS` the options it adds.

`WITHOUT` takes any of `iq_stream`, `spectrum_engine`, `downmixers` and `net_test`; such a
build lands in a directory of its own, and its release's name carries the features left out.

Built from a tag pushed to GitHub, every board's release of that version is published as the
GitHub release of the tag, with `gh` logged in (`gh auth login`). A release that exists already
is not replaced:

```sh
make github_release VERSION=0.1               # build/release's v0.1 tarballs as the release v0.1
```

## The release

One directory per language, so that each reader takes its own:

| Directory | Holds |
|---|---|
| `bitstream/` | `zesdr.bit`, and `ps7_init.tcl`, the processor's set-up the loader is built from |
| `c/` | the register map's headers (`csr.h`, `soc.h`, `system.h`, and `csr_blocks.h`, the register blocks user space may open), the packet formats' (`formats/`) and the shared constants' (`zesdr_constants.h`) |
| `go/` | the register map as a Go package, `regs/csr.go` |
| `python/` | the packet formats' readers and the shared constants; `formats.py`, the formats' generator, for software that generates its own, on Python's standard library alone; and `bitqan/`, the formats' descriptions it reads and the packets' plain-Python modules (numpy beside the standard library) that software reads the packets with |
| `devicetree/` | the register blocks' nodes, `zesdr-csr.dtsi` |
| `registers/` | the register map as `csr.csv` and `csr.json`; in `docs/`, a page per register block |
| `BOARD`, `WITHOUT`, `VERSION` | the board, the features left out, the version |

Published releases are on the repository's
[releases page](https://github.com/ZeSDR/ZeSDR-gateware/releases).

## Licence

Apache License 2.0, see [LICENSE](LICENSE). Third-party software keeps its own terms; it is
listed in [the third-party register](3rdparty.md).

This project was developed with the help of an AI coding agent.
