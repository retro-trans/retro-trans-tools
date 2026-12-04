# Third-party components

## DolphinTool RVZ conversion (Windows)

RVZ-enabled Windows builds include the unmodified official DolphinTool 2609a,
copyright Dolphin Emulator Project and contributors, as a separate converter
process. The pinned official distribution's `COPYING` and complete `Licenses/`
directory are retained in `licenses/dolphin-tool` in the portable ZIP and inside
the embedded converter bundle. Original source licensing is GPL-2.0-or-later
and the per-file licenses described by upstream COPYING; no game assets or
Dolphin GUI are distributed or launched.

Exact corresponding source:
https://github.com/dolphin-emu/dolphin/tree/409881c34357d0f105fd473167d15ab0bd9c1628
([download archive](https://github.com/dolphin-emu/dolphin/archive/409881c34357d0f105fd473167d15ab0bd9c1628.zip)).
The original binary archive and pinned hashes are recorded in `RVZ-NOTICE.txt`;
`scripts/bundle_rvz.py` reproduces the converter bundle from that archive.

## Dreamcast DCP process engine

DCP-enabled builds include a separate self-contained process compiled from
Universal Dreamcast Patcher 2.1.8, commit
`8b352f959bcc56ab39174c9e311b7ab7f0d522a2`, by Derek Pascarella (ateam).
Source and license: https://github.com/DerekPascarella/UniversalDreamcastPatcher .
The helper/bridge is distributed under GPL-3.0; `UDP-GPL-3.0.txt` and
`CORRESPONDING-SOURCE.zip` accompany the engine and the Windows package's
`licenses/dcp` folder. The source archive preserves upstream notices for
DiscUtilsGD (MIT), xdelta3 (Apache-2.0), and native CHD/LZMA dependencies.
The self-contained .NET runtime and System.IO.Hashing are Microsoft components;
their included runtime license and third-party notices remain in the bundle.
The helper runs as a separate process and exchanges JSON with Retro Trans.

## Mac test build

Mac builds include the official xdelta3 3.2.0 executable for the selected
architecture and Homebrew's native chdman with its runtime libraries.
PyInstaller rewrites dependency paths and ad-hoc signs packaged binaries;
the runtime hashes describe the final bundled bytes. Homebrew package receipts,
dependency license files, Python/Tcl notices and the xdelta license are retained
under `Contents/Resources/retro_trans/resources/native/licenses`.
Homebrew rom-tools sources: https://formulae.brew.sh/formula/rom-tools ;
MAME sources: https://github.com/mamedev/mame .
Vita3K Mac DMGs are downloaded from the publisher and are not bundled or
re-hosted. MX AES/CMAC uses the macOS system CommonCrypto library; the same
user-supplied, hash-identified PPSSPP EXE is read as data, not executed.

Mac builds include certifi 2026.7.22 and its Mozilla CA certificate bundle for
verified HTTPS independently of developer-installed Python certificates.
Certifi is licensed under MPL-2.0; its full license is retained as
`native/licenses/certifi-LICENSE.txt`. Source: https://github.com/certifi/python-certifi .
Certificate and hostname verification stay enabled.

## Windows HTTPS verification

Windows builds include truststore 0.10.5 (MIT), copyright Seth Michael Larson,
to validate HTTPS certificate chains with Windows CryptoAPI and Windows-managed
trust roots. Certificate and hostname verification remain required. Source:
https://github.com/sethmlarson/truststore . The complete license accompanies the
portable ZIP in `licenses/truststore/licenses/LICENSE` and is embedded in the
standalone EXE's `truststore-0.10.5.dist-info/licenses/LICENSE`.

## Optional Vita3K package conversion

Vita rePatch downloads the unmodified official Windows x64 archive directly
from the [Vita3K continuous release](https://github.com/Vita3K/Vita3K/releases/tag/continuous).
It is not embedded in Retro Trans, rebuilt, or re-hosted by this project.
The publisher's SHA-256 and byte size are verified before extraction; all
archive files and notices remain intact in the temporary engine directory.
Vita3K's [source and license](https://github.com/Vita3K/Vita3K) remain available
from its publisher. Hardware rePatch uses the official installer for decryption.
The new Vita3K PKG-output flow also uses an independently written native PFS/PKG
writer and verifies its output with a second isolated official installation.

## Vita PFS/PKG format and cryptography

The profile-driven writer follows formats observed in
[Vita3K/psvpfsparser](https://github.com/Vita3K/psvpfsparser) at
`d14381f871a69009bd18b2aaec2213a6738bebba` and
[pkg2zip](https://github.com/mmozeiko/pkg2zip) at
`9222c4e00235dfe7914e9db0cc352da07e63d9f9`. It contains no copied parser
implementation. Public format constants have provenance in
`resources/vita-pfs-format.json`; these are not personal or title-specific licenses.

AES is provided by pyca/cryptography 47.0.0 (Apache-2.0 OR BSD-3-Clause), with
cffi and pycparser dependencies. Complete dependency license trees, including
cryptography's bundled component notices, accompany packaged apps. Source:
https://github.com/pyca/cryptography . No license keys are downloaded or bundled.

## xdelta3 3.2.0

Copyright Joshua MacDonald and the xdelta contributors. Licensed under Apache
License 2.0; the full license is included as `licenses/XDELTA-LICENSE.txt` in the
distribution and `retro_trans/resources/XDELTA-LICENSE.txt` in the source.

The unmodified official Windows x64 archive is bundled and checked before each
extraction. Source and release: https://github.com/jmacd/xdelta/releases/tag/v3.2.0

ZIP SHA-256: `af8ef036cb077a48df080c9a8ac1be4a6e7511c32d11f8bec89b6803a9e52576`.
The archive's own README is retained inside the bundled archive.

## chdman 0.289

The unmodified official Windows x64 chdman executable is bundled for offline
CHD conversion. Copyright Aaron Giles, MAMEdev and contributors. The tool's
source is marked BSD-3-Clause; the original distribution notices and full
license texts accompany it in `licenses/chdman` and in the bundled engine ZIP.

- Source: https://github.com/mamedev/mame/tree/mame0289
- Official release: https://github.com/mamedev/mame/releases/tag/mame0289
- Official archive: `mame0289b_x64.exe`, 87,626,249 bytes.
- Archive SHA-256: `a1aa7912168c9d1b05e611906bc21b8b9be3935822aead36d12a1da363150b7d`.
- Executable SHA-256: `8a74468e3b0879698835b57c3b58e88e5a51e4de73bee6ef755c28530b5b040f`.
- Bundled ZIP SHA-256: `39c4cc4f8dc4da8422c378886458745fba1304ebe7bc8f69ebbd30baa97fdfeb`.

`scripts/bundle_chdman.py` verifies the official archive before extracting the
engine and its notices into a reproducible ZIP. The runtime verifies that ZIP
before extracting the named executable into a private temporary folder.
This MAME build requires x86-64-v2 CPU functionality for CHD operations.

## Python, Tcl/Tk, and PyInstaller

The standalone executable includes the Python runtime and Tcl/Tk. Their licenses
are included in the distribution's `licenses` folder. PyInstaller packages these
components under their respective licenses; its bootloader exception permits
distribution of the packaged application.

- Python: https://docs.python.org/3/license.html
- Tcl/Tk: https://www.tcl-lang.org/software/tcltk/license.html
- PyInstaller: https://pyinstaller.org/en/stable/license.html

## PS2 memory-card format reference

The read-only card reader follows the allocation and directory formats documented
by Ross Ridge's public-domain [mymc](https://github.com/ps2dev/mymc), particularly
`ps2mc.py` and `ps2mc_dir.py`. PSU packaging follows `ps2save.py`'s public-domain
EMS container format. It does not include mymc's card writer or ECC engine.

## MX Portable savedata format references

The independently written MX mode-3 reader follows the format described by
PPSSPP's [sceChnnlsv.cpp](https://github.com/hrydgard/ppsspp/blob/master/Core/HLE/sceChnnlsv.cpp)
and [SavedataParam.cpp](https://github.com/hrydgard/ppsspp/blob/master/Core/Dialog/SavedataParam.cpp).
PPSSPP source and executable code are not bundled or linked. AES uses Windows
CNG. No game or KIRK key material is distributed: the experimental reader requires
the user's hash-identified game and installed PPSSPP executable. The app reads
selected key material in memory only. These keys are not saved in reports,
caches, or conversion outputs. The development-only native layout verifier
optionally uses Unicorn, which is not part of the application runtime.

## Linux runtime and native tools

The Linux package uses official xdelta 3.2.0, Ubuntu's MAME chdman, and
DolphinTool built from Dolphin commit
`409881c34357d0f105fd473167d15ab0bd9c1628`. Exact binary hashes, source-package
versions/URLs, corresponding license texts, and Dolphin dependency notices are
in `_internal/retro_trans/resources/native/linux-x86_64/licenses` and the adjacent
`manifest.json`. The build scripts record the pinned Dolphin source and selected
submodule revisions. The self-contained DCP helper ships its corresponding source
and .NET notices in the adjacent `dcp/linux-x64` directory.

Linux MX AES uses the bundled cryptography library and OpenSSL. Their notices,
Python/Tcl/Tk notices, certifi's Mozilla certificate-bundle license, and
PyInstaller's license are included with the Linux runtime notices.

## Translation patches

The local MX BGM Windows test build includes FFmpeg 8.1.4 and atracdenc as
separate executable programs (LGPL-2.1-or-later). Exact revisions, executable
hashes, complete corresponding source including dependency notices, license
texts and build instructions are bundled under `resources/native/audio`.
`scripts/bundle_bgm_audio.py` reproduces these tools. The minimal FFmpeg build
uses built-in audio decoders only, with networking and external codec libraries
disabled. No game music is included. HopTool inspired the input-format support;
its Java application code and modified game assets are not included.

Patches retain the terms published by their respective repositories. No game
binary or translation patch is included in the executable; patches are downloaded
when selected. The bundled catalog contains release metadata and hashes only.
