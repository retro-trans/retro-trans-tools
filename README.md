# Retro Trans

A compact native patching toolkit for [retro-trans](https://github.com/retro-trans)
releases. Download verified translations, recognize original or already-patched
files, and save a new verified copy. No game files or licenses are included.

**0.5.24** fixes Windows HTTPS certificate-chain verification and includes current
builds for every supported platform in [Releases](https://github.com/retro-trans/retro-trans-tools/releases/latest):

| Platform | Download | Notes |
| --- | --- | --- |
| Windows x64 | EXE or portable ZIP | Windows 10/11; native certificate verification. |
| macOS | Apple Silicon or Intel ZIP | Native app; ad-hoc signed, not notarized. [Mac instructions](docs/MAC_TEST_BUILD.md). |
| Linux x86-64 | Portable tar.gz | glibc 2.39+ and X11/XWayland; [Linux instructions](docs/LINUX.md). |
| Android ARM64/x86-64 | Preview APK | Android 8+; [preview scope and instructions](android/README.md). |

Python, .NET and separate patch engines are bundled where needed. Platform feature
sets differ: Vita PKG rebuilding is Windows-only; RVZ is Windows/Linux; Android
supports Automatic/manual xdelta and experimental DCP, with combined-source assembly,
CHD/RVZ, save tools and Vita PKG deferred. Desktop includes combined-source patches,
PS3 DLC, CHD, DCP and save tools. All releases wait for every platform build to pass.

## Use

The desktop app includes **Music** for MX Portable PSP ISOs.
Load a Japanese or English ISO, select a track (81 is the title screen), and
extract its ATRAC3 audio or choose WAV, MP3, FLAC, M4A/AAC, OGG/Opus, AIFF,
WMA, or audio from MP4/MKV/WebM/AVI. Desktop builds convert offline to
matching ATRAC3 automatically; prepared ATRAC3 RIFF files also work directly.
Whole-track looping is the default. Loop points can be removed, entered in
seconds, or preserved from prepared ATRAC3 files. Other formats' embedded loops
are not imported; choose Whole track or Custom seconds.
The tool saves a fully verified new ISO; the source, translation, artwork and
voices stay unchanged. Encoded music must fit the existing slot; longer songs
are rejected, never silently shortened. Keep a clean ISO for official updates; custom music
changes the image's catalog identity. See **Music → Instructions**.
Developer build and validation instructions: [docs/MX_BGM.md](docs/MX_BGM.md).

**Music** also supports experimental SRW Z PS2 insertion for Original and
PlayStation 2 Best. Songs convert offline to 44,100 Hz mono and stream from the
disc, with one replacement per clean ISO in this first implementation. Keep a
clean ISO for translation updates. See [SRW Z music](docs/SRW_Z_BGM.md) for limits
and validation status.

**MX (PS2)** music replacement supports Japanese and compatible English
SLPS-25345 ISOs with verified sound drivers. It lists 77 individual music banks
and streams replacement songs up to 30 minutes in mono.
One replacement per clean ISO; preserve the clean copy for translation updates.
Physical PS2 testing is pending. See [MX music](docs/MX_BGM.md).

**Z2 Hakai-hen and Saisei-hen (PSP)** Japanese ISOs support extraction and
in-slot music replacement with verified encrypted archives. Common audio
converts to ATRAC3plus; the Music tab shows the converted duration limit.
Keep a clean ISO for updates. See [Z2 music](docs/Z2_BGM.md).

Run **Retro-Trans.exe** on 64-bit Windows 10/11. The title bar shows the app version.
The app scans files directly
beside its EXE and identifies supported originals and previously patched versions.
It selects a file automatically only when one match is found. Use the selector
when several match, or **Browse** to a file in any other folder.
For a release that requires several files, use **Folder…** to select the disc
folder, or browse to one of its tracks or its CUE/GDI. The app selects the
complete patch solution and checks every required component.

- **Automatic:** choose Latest, Next version only, or a specific published version.
  Review the route, choose a new output filename, and click Patch. Desktop
  xdelta routes reuse the selected file's hash while its path, file identity,
  size and timestamps match. If those change, the app hashes the source again.
  Every downloaded patch and every output in the chain is verified.
  Multi-file solutions save a new folder containing all verified patched tracks
  and the declared unchanged tracks and descriptor. **Route details** shows each
  file's patch sequence. Missing or duplicate required files block the operation.
- **Apply xdelta:** choose any source binary, local xdelta patch, and new output.
  This uses xdelta checks without requiring catalog recognition.
- **Automatic → Folder…** recognizes installed PS3 DLC for Z3 Jigoku-hen
  (`NPJB00520`) and Tengoku-hen (`NPJB00692`). Choose the game's folder or
  its `USRDIR/DLC` folder. On **PS3 DLC**, select the matching English ISO or
  game folder and a new output folder. Leave Local patch blank to find a
  compatible published bundle or choose a local PS3 DLC ZIP. Click **Create
  DLC copy** and follow the generated INSTALL.txt. Only owned packs are
  copied. The app leaves installed data and licenses untouched.
- **Automatic — Dreamcast DCP:** browse to a recognized original CUE/GDI with
  all companion tracks. After upgrading, click **Refresh catalog** first to
  update any older cached catalog. Then select the version and output format,
  choose a new folder and click Patch (GDI, CUE/BIN or CHD output).
  DCP is downloaded automatically; it is not treated as a raw-track xdelta.
  Initial Black/Matrix AD recognition uses the published original raw-track
  fingerprints. CHD inputs and alternate GDI layouts can use the separate DCP tab.
- **DCP:** choose a Dreamcast GDI/CUE/CHD, one local `.dcp` patch and a new output
  folder. Apply full or compatible version-upgrade patches and save GDI, CUE/BIN
  or CHD. The bundled engine works offline. See [DCP instructions](docs/DCP.md).
- **Automatic — Vita PKG:** select the original game PKG, its matching local work.bin/.rif and a new translated PKG filename. On Patch, the app discovers the newest compatible small component ZIP, decrypts the original locally, applies deltas/extras, rebuilds encrypted PFS/PKG and verifies a second isolated native installation before saving. Requires Windows and temporary space according to the game's release notes (12 GB for Z3); private releases use existing GitHub CLI sign-in. Translation downloads are small; a first-use official Vita3K runtime download is separate. No license is downloaded or uploaded. Whole-PKG xdelta remains withdrawn. See [Vita flow](docs/VITA_PKG.md).
- **Vita — local PKG override:** select Vita3K PKG with the same original/license/output, and choose a downloaded small Vita-PKG-patches.zip or VITA-PKG.json under Local patch. Blank uses release discovery.
- **Vita3K — installed CPK:** install the original game with its matching license, close Vita3K, then select its installed CPK in **Apply xdelta** with the downloaded small translation delta and a new output filename. Verify the output before replacing the installed file with a backup. The current app and published 0.5.4 both support this route. Automatic also supports ordinary binary releases when their standard manifest is in the accessible catalog. Whole-PKG xdelta remains withdrawn because distributing differences between rebuilt encrypted packages can produce a package-size delta. No license is read during CPK patching. See [Vita instructions](docs/VITA_PKG.md).
- **Vita — Hardware rePatch:** select your original Vita PKG, the **matching work.bin for that exact game**, and a new output folder. Leave **Local patch** blank to discover the matching hardware release, or choose its `*-Vita-rePatch-patches.zip`. The official Vita3K tool decrypts the original in an isolated temporary folder, then the app verifies and creates `rePatch/<TITLE_ID>`. Copy that folder to your hardware Vita with compatible rePatch and the original game installed. Needs internet and 6 GB temporary space. The license stays local. Asset-only profiles preserve the executable and authentication; profiles that patch an executable still require sanitized authentication. The legacy Z3 online profile remains a fallback for PCSG00264. See [hardware instructions](docs/VITA_REPATCH.md).
- **Save conversion — Z3:** convert Jigoku-hen saves from RPCS3 to Vita3K, the reverse, or
  both directions. Select both save folders and a new output folder, close both
  emulators, then **Check saves** and **Convert saves**. Includes backups, verified
  ZIPs, and import instructions. Works offline. Supports decrypted emulator saves
  (NPJB00520 / PCSG00264); physical-console decryption and signing are not included.
  See [save conversion instructions](retro_trans/resources/Z3-SAVE-CONVERSION.txt).
- **Save conversion — MX (experimental):** create PS2 ↔ PSP manual-save test
  candidates at the reviewed early Hugo/Cerberus intermission, using fresh
  PS2 English-port and PSP English 0.4.9 saves. PS2 output targets local 0.1.18;
  the earlier fresh 0.1.14 sample remains compatible. Includes authenticated
  mode-3 PSP input, PPSSPP plaintext output, PS2 PSU packaging, preservation of
  all favorite-series choices, one PSP difficulty checkbox, backups and an audit. The
  first PSP candidate was reported working in PPSSPP; **PS2 loading and a full
  save/reload cycle remain unverified**. Other checkpoints, stock PS2, system saves and battle
  suspend are unsupported. Use a separate test card/profile. See the
  [MX instructions](retro_trans/resources/MX-SAVE-CONVERSION.txt) and
  [implementation notes](docs/MX_SAVE_CONVERSION.md). The app includes no game
  keys: encrypted input uses the user's reviewed PSP ISO/BOOT.BIN and installed
  PPSSPP 1.20.4 Windows x64 executable; AES runs through Windows CNG.

The original files are never overwritten. Existing output files are refused.
Cancelling a job removes unfinished output. Files stay on your computer and are
never uploaded. ISO, BIN, VPK, and other binary formats are handled as exact bytes.
Supported CHDs are unpacked with your permission into a new child folder; ZIP, 7z and
other archives still need to be extracted separately.

The engines and initial catalog are bundled, so manual xdelta, DCP and CHD conversion work offline from
the first launch. Automatic mode can also use cached patches offline. Network
access is needed for new catalogs, new patch downloads, app updates, and the
official package-conversion tool used by the Vita rePatch workflow.

### CHD disc images

Browse to a CHD or put it beside the EXE for automatic scanning. Choose **CHD**
or **Original format** in the output selector; CHD inputs default to CHD output.
Scanning lists CHDs without extracting them. When you select one, the app asks
before unpacking and shows the destination and required disc space. It creates
`<game>-unpacked` beside the CHD (or a numbered new folder if that name exists).
It then selects the extracted ISO, or BIN with a CUE for raw CD sectors, verifies
its catalog identity, and waits for you to click **Patch**. The extracted source
is kept and reused; clicking Patch does **not** unpack the source a second time.
You can browse to that extracted file again in a later session.

The app applies the patch route and optionally compresses the result back to CHD. A new CHD is extracted
again and compared with the verified patched disc before it is saved. The
original CHD and extracted source are preserved. No separate chdman installation is needed.

Automatic and Apply xdelta support standalone **CHD v5 DVDs** and **single data-track CDs** in MODE1/2048,
MODE1/2352 or MODE2/2352, without gaps or subchannels. CD BIN output includes a
new CUE sheet, and an existing CUE is also refused. Multi-track/audio CDs,
GD-ROM, parent-dependent CHDs, hard disks and other layouts are rejected.
Unpacked Dreamcast tracks are supported through explicit multi-file solutions.
For Dreamcast GD-ROM CHD extraction and recompression, use the separate **DCP**
tab with a compatible `.dcp` patch.

The actual extracted bytes are verified before patch downloads or patch
execution. Compressed file size and filename are not binary identities.

In **Apply xdelta**, leave **Unpack CHD input before patching** enabled for
patches intended for the original ISO/BIN. This also asks before keeping and
selecting the extraction; click **Apply patch** after it finishes. Disable it only for a patch made
against the compressed CHD file itself, and choose **Original format**. Manual
mode retains xdelta checks; CHD round-trip checks do not add a catalog identity
that the manual patch did not provide.

Allow space beside the CHD for the retained extracted source, and temporary
space on the output drive for the largest pair of patch
steps. CHD output also needs room for the final disc, compressed copy and
verification extraction (conservatively three times the target disc size),
plus 64 MiB. Cancellation or failure during extraction removes unfinished files;
completed extractions remain available even if identification or patching fails.

### PS3 installation data

Every catalog-recognized PS3 patch shows an installation warning before patching
and keeps the reminder in its completion message. Manual mode also shows the
reminder; recognized PS3 disc headers and PS3_GAME paths trigger the dialog.
Before playing, close the game/emulator and delete the related **old installation
data**, so it is rebuilt from the patched files. On PS3, use **Game Data Utility**,
not **Saved Data Utility**. On RPCS3, remove only the matching installation-data
folder under `dev_hdd0/game` (SRW Z3 Jigoku-hen: `BLJS10256_DATA`). Keep your game
images, saved games, and other games. The patcher never deletes installation data.

The bundled official chdman 0.289 requires a CPU supporting x86-64-v2. Engine
documentation: [MAME chdman](https://docs.mamedev.org/tools/chdman.html).

### Versions and routes

The initial catalog supports SRW-Z's 9 published releases through v0.9.83: 21
patches and 13 Original/Best binary identities. Older releases retain their
published SHA-1 verification; SHA-256 is preferred whenever available. All new
standard releases require SHA-256. Recognition uses content, not filenames.

Latest means the latest *reachable* version for your binary; the route also shows
when a newer published version cannot be reached. Next version only applies one
compatible upgrade. Older targets are available only when a compatible route
exists; the app never attempts to reverse an ordinary xdelta patch.

Multi-step upgrades prefer fewer patch operations, then smaller downloads. Allow
space for the largest pair of consecutive intermediate images plus 64 MiB; the
app checks this before beginning. Downloads also need space in the cache drive.

### Application updates and local storage

The app checks stable releases at startup, downloads verified updates in the
background, and installs them on the next launch. It never interrupts patching.
A hidden helper checks startup, replaces the exited EXE, and retains the previous
version as `.previous`; failed startup restores it. A non-writable installation
folder leaves the existing app usable. See **About / Updates** for status.

Settings, verified downloads, the last valid catalog, and pending updates live
under `%LOCALAPPDATA%\RetroTrans`. Updates are tracked per EXE location. Game files
are scanned only in the EXE's real folder, not a temporary extraction directory.
GitHub API limits apply; network failures retain the saved catalog. A stalled
network operation may take up to the 30-second socket timeout to cancel.

The executable is not code-signed. Windows ARM64 depends on x64 emulation and has
not been tested. Builds are tested using generated binaries; game-specific
playtesting is a separate activity.

## Publish a compatible game patch

Use the [release standard](docs/RELEASE_STANDARD.md) and
[example configuration](examples/release-config.json). Build locally:

```powershell
python -m retro_trans.release build release-local.json --out release-v1.2.0
python -m retro_trans.release validate release-v1.2.0
```

The builder generates full/incremental patches, applies every one, verifies the
results, and produces the manifest, checksums and validation report. Publish only
those artifacts and optional extras, never the game binaries. The central catalog
workflow discovers new standard releases hourly; it can also be run manually.

## Development

### Local diagnostic logs

Use **Open logs** at the bottom of the app after a failure. Share the newest
`.log` file and its `.log.1` companion if present. Nothing is uploaded
automatically. Logs contain UTC timestamps, app/OS/Python versions, operation
IDs, phase changes, download/cache decisions, Vita input mode, file-check
results, and exception types with code locations. Missing, wrong-size and
wrong-hash patch failures are distinguished.

Logs deliberately exclude full local paths, account names, raw exception
messages, URLs/headers, subprocess arguments/output, environment variables,
work.bin contents, zRIF/keys, game data and save contents. Only recognized
public Vita patch filenames and public download/patch hashes are recorded.
Review files before sharing.

- Windows: `%LOCALAPPDATA%\RetroTrans\logs`
- Mac: `~/Library/Application Support/RetroTrans/logs`

The five newest sessions are retained; each rotates at 512 KiB with one backup
(about 5 MiB maximum for those sessions). Failure to write a log does not stop
patching. The logging directory follows `RETRO_TRANS_DATA_DIR` in isolated tests.

### HTTPS certificate errors

Windows downloads use the Windows native certificate verifier through bundled
truststore; Mac/Linux use the bundled certifi CA list. Certificate and hostname
checks remain enabled, including redirected downloads. Windows can build chains
using its managed roots and fetch missing intermediate certificates.

If GitHub certificate verification still fails, check the computer's date/time
and install pending Windows updates. On a managed network, ask the administrator
to check the HTTPS proxy's certificate configuration. Do not disable certificate
checking or install certificates from an unknown source. **Open logs** records
the verifier and certificate error code without certificate contents or credentials.

### Running from source

The runtime uses Python's standard library and Tkinter. Use Python 3.12+ with
Tkinter for new builds; the source requires Python 3.10+. Packaged apps include
Python and all dependencies.

```powershell
python -m pip install -e .
python -m retro_trans
python -m unittest discover -s tests -v
python -m retro_trans.catalog_builder
powershell -ExecutionPolicy Bypass -File scripts/build.ps1 -Python python
```

The build script installs PyInstaller 6.22.3 in a local `.venv`, runs tests, and
creates `dist/Retro-Trans.exe`, `dist/Retro-Trans-Windows.zip`, and `dist/UPDATE.json`.
Use `-OutputDirectory dist/v0.2.0` if another build is still running. Build artifacts,
private release configuration, caches, and integration checkouts are ignored by Git.

The packaged startup check is offline and opens no visible window:

```powershell
& '.\dist\Retro-Trans.exe' --health-check '.\health.json'
```

Tests cover real xdelta creation/apply and release-builder round trips, chain
verification, scanning, edition separation, historical hashes, immutability,
failure cleanup, update staging/rollback, and the native interface. Set
`RETRO_TRANS_ONLINE_TEST=1` to additionally verify live SRW-Z downloads.

CHD tests use synthetic DVD/CD images and the bundled engines, including
recognition, extraction/patch/compression round trips, cancellation, unsupported
layouts, false header hints, output preservation and offline operation. The
pinned engine bundle is reproducible with `python scripts/bundle_chdman.py`
(requires 7-Zip only on the build machine).

The Z3 converter is maintained in `retro_trans/z3_saves.py`, migrated from the
SRW Z3 project's standalone tool. Synthetic tests cover both directions, native
checksums, metadata preservation, slot mapping, backups, cancellation, and
changed-source rejection. Converted saves still need an in-game load/save test.
For command-line use, omit `--write` to check without creating output:

```powershell
python -m retro_trans.z3_saves --ps3-save-root "D:/RPCS3/dev_hdd0/home/00000001/savedata" --vita-save-root "D:/Vita3K/ux0/user/00/savedata/PCSG00264" --output "D:/Converted/Z3-new" --direction both --write
```
