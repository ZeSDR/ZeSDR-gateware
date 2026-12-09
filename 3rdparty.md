# Third-party software

The register of the third-party software this repository's builds fetch. None of it is copied
into the repository. Each keeps its own licence and notices; the project's own code is under
the Apache License 2.0 ([LICENSE](LICENSE)).

## Python packages

Installed by `make venv` from [requirements.txt](requirements.txt), each pinned.

| Package | Source and version | Licence | How it is used |
|---|---|---|---|
| LiteX | [enjoy-digital/litex](https://github.com/enjoy-digital/litex), commit `afed66238638fac1d1e13c3edd6568cdccea5356` | BSD-2-Clause | The gateware's SoC, its register bus and CSR classes, its stream and FIFO components, the Zynq PS's class and the build's Vivado flow |
| Migen | [m-labs/migen](https://github.com/m-labs/migen), commit `e19524c963a8342952840983047557707fbe0b6a` | BSD-2-Clause | The language the gateware is written in |
| LiteEth | [enjoy-digital/liteeth](https://github.com/enjoy-digital/liteeth), commit `a54c730c323f271e5b5a33d48df54f6ce2d58c0a` | BSD-2-Clause | The gateware's Ethernet MAC core |
| LiteICLink | PyPI, 2025.4 | BSD-2-Clause | Required by LiteEth; the gateware uses none of it |
| NumPy | PyPI, 2.5.5 | BSD-3-Clause | The packet formats' readers (`format_reader.py`, the generated `zesdr_formats.py`) and the spectrum datagram's `packets.py` |

## GitHub Actions

Used by the workflow [release.yml](.github/workflows/release.yml), each pinned by its commit.

| Action | Source and version | Licence | How it is used |
|---|---|---|---|
| `actions/checkout` | [actions/checkout](https://github.com/actions/checkout), tag `v7.0.1`, commit `3d3c42e5aac5ba805825da76410c181273ba90b1` | MIT | Checks the repository out for the boards' list and each board's job |
| `actions/upload-artifact` | [actions/upload-artifact](https://github.com/actions/upload-artifact), tag `v7.0.2`, commit `cf430e030ddbb5b0abf93d22962f4752f3646cd9` | MIT | Keeps each board's release without the bitstream as the run's artifact |

## Tools

| Tool | Source and version | Licence | How it is used |
|---|---|---|---|
| Vivado | AMD, 2025.2, installed by the user; found through `LITEX_ENV_VIVADO` | AMD's licence (the Standard edition free for the XC7Z020) | Synthesis, placement, routing and the bitstream (`make gateware`) |
