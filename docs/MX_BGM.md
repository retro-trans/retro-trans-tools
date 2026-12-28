# MX Portable music

The compact **Music** tab edits Japanese and English ULJS-00041 PSP ISOs.
Select an ISO, a numeric track (81 is the title screen), a music file and a new
output filename. Click **Replace music**. The original ISO stays unchanged.

**The custom-music ISO cannot receive normal translation updates.** The app
warns before replacement. Keep a clean ISO, apply future translation updates to
that clean copy, then reapply your music to a new output. This also applies to
PS2 playback-code modifications; future game versions need compatible hooks.
PS2 MX is supported starting with v0.5.26; v0.5.25 only supports MX Portable.
SRW Z PS2 support is described in [SRW Z music](SRW_Z_BGM.md).
The two PSP Z2 games are described in [Z2 music](Z2_BGM.md).

## MX for PS2

Select a clean Japanese or compatible English **SLPS-25345** ISO in Music.
The app verifies the full hashes of the sound driver and its dependencies,
then lists 77 individual music banks. Multi-cue banks and movie/streamed music
are excluded. Unknown or previously customized sound drivers are rejected
before any output is written.

Full-length songs convert offline to **44,100 Hz mono**, up to 30 minutes.
The adapter streams from appended disc data, so the song does not have to fit
the original instrument bank. Whole track, No loop and Custom seconds work;
Keep file loop means no loop on PS2. Loop boundaries align to 28-sample ADPCM
blocks. Extract writes a ZIP of the original sequence, instrument and sample
bank; it does not render the original song to WAV.

This implementation accepts **one replacement per clean ISO**. The original
ISO is never modified. The complete resulting ISO is compared with the source,
allowing only the selected bank metadata, its table row, the sound-module
directory entry, the volume size and appended audio/adapter data to change.
Other music, voices, text, artwork, version footer and saves are preserved.

The PS2 playback adapter remains experimental. Physical hardware testing is
pending. Apply future translation updates to the clean ISO, then reapply music.
Japanese and English emulator playback, whole-file verification and loop
measurements are recorded in [0.5.26 validation](releases/v0.5.26-mx-validation.json).

## MX Portable audio formats

Desktop builds accept WAV, MP3, FLAC, M4A/AAC, OGG/Opus, AIFF, WMA,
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
