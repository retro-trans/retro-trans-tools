# MX Portable music

The compact **Music** tab edits Japanese and English ULJS-00041 PSP ISOs.
Select an ISO, a numeric track (81 is the title screen), a music file and a new
output filename. Click **Replace music**. The original ISO stays unchanged.

**The custom-music ISO cannot receive normal translation updates.** The app
warns before replacement. Keep a clean ISO, apply future translation updates to
that clean copy, then reapply your music to a new output. This also applies to
PS2 playback-code modifications; future game versions need compatible hooks.
PS2 MX full-length playback support is still in development. SRW Z PS2 support
is available separately; see [SRW Z music](SRW_Z_BGM.md).

The local Windows build accepts WAV, MP3, FLAC, M4A/AAC, OGG/Opus, AIFF, WMA,
MP4, MKV, WebM and AVI. Video inputs use their first audio stream. Common
unencrypted codecs are supported; an extension alone does not guarantee a
supported codec. Audio becomes 44.1 kHz stereo ATRAC3 using the selected track's
192-, 304- or 384-byte block size. Prepared matching ATRAC3 RIFF files bypass
conversion, including ATRAC3 files named `.wav`.

Whole-track looping is the default. Custom loop times refer to the converted
44.1 kHz audio, with an exclusive end time. **Keep file loop** preserves only
prepared ATRAC3 loop metadata; converted ordinary files have no embedded loop.
Source PCM/other-container loop tags are not imported.

The completed music must fit the proven existing slot. Longer songs are
refused before copying the ISO, without silent truncation or archive growth.
Cancelling terminates only the converter launched by this operation and removes
its temporary files. Whole-image verification permits changes only in the
selected music slot and its SSTM length field. Other music, voices, translation
and artwork remain byte-identical. Keep the clean ISO for official upgrades.

## Native tools and local builds

`python scripts/bundle_bgm_audio.py` builds pinned, unmodified FFmpeg and
atracdenc, packages licenses and complete corresponding sources, and records
SHA-256 hashes verified before conversion. The Windows build uses MSVC for
atracdenc and MinGW-w64/Git Bash for a small static FFmpeg with no networking or
external codec libraries. Override `--generator`, `--mingw`, or `--bash` for
your toolchain. `--use-built` packages an existing local build for development.
The Windows test EXE includes both tools and works offline without installation.

Run `python -m unittest discover -s tests -p test_bgm_audio.py -v` after bundling,
then the complete test suite and packaged conversion check. `tests/fixtures/bgm-audio`
contains generated sine waves only. No game files or user music are distributed.

The source build script also has Unix build commands (libsndfile development
files required), but macOS/Linux packaging, dependency copying/signing and native
playback are not validated yet. Android's BGM UI/encoding is not implemented.
Before any release, complete the project's all-platform build/validation gate;
do not substitute this local test EXE for a public release.

Packaged conversion can be tested without UI automation:

```text
Retro-Trans.exe --mx-bgm-replace source.iso --track 81 --audio music.mp3 --output custom.iso --loop whole
```

No publish or push is performed by these commands. Physical PSP and battle
playback still need validation; title-screen looping is tested in isolated PPSSPP.
