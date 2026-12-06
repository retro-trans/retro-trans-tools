# SRW Z2 music replacement

The desktop **Music** tab supports the Japanese PSP discs:

| Game | Disc ID | Disc version | Audio slots |
| --- | --- | --- | --- |
| SRW Z2 Hakai-hen | ULJS-00379 | 1.01 | 97 |
| SRW Z2 Saisei-hen | ULJS-00460 | 1.01 | 129 |

Choose the ISO, load tracks, and extract a track to identify it. Track numbers
are one-based positions in `DATA001.BIN`, including short musical cues. The
title-screen track is **96** for Hakai-hen and **126** for Saisei-hen. Pick
replacement audio, a loop setting, and a **new ISO filename**, then click
**Replace music**. The original is preserved. To replace another song, select
the previous output as the next input and save another new copy.

WAV, MP3, FLAC, M4A/AAC, OGG/Opus, AIFF, WMA and supported audio/video
containers convert offline to 44.1 kHz stereo ATRAC3plus. Prepared stereo
ATRAC3plus RIFF files can be used directly. The encoded song must fit
the original slot; oversized songs are rejected without truncation. Loop
options are Keep file loop, No loop, Whole track and Custom seconds. The bundled
ATRAC3plus encoder uses 2048-byte frames (about 353 kbps), so converted songs
have a shorter duration limit than the original lower-bitrate songs. The Music
tab shows this limit before replacement. Prepared lower-bitrate ATRAC3plus
files can fit longer songs. ATRAC3 inputs are converted: the games allocate
only ATRAC3plus decoder slots.
Loop metadata does not override the game's playback policy: one-shot cues may
still play once even when Whole track or Custom seconds is selected.

**Custom-music ISOs cannot receive normal translation updates.** Update a clean
ISO first, then reapply your music. Existing PSP game-data installations can
still contain the original songs: play without that installed game data, or
reinstall game data from the customized ISO. **Keep your saved games.** The
tool never deletes installed data or saves.

## Validation and scope

The tool validates the disc ID, disc version, executable SHA-256, exact track
layout, PGD header, block table and each accessed encrypted block. Replacement
preserves RIFF slot sizes using a JUNK chunk, re-encrypts only the affected
blocks, and updates their authenticated table and header. It verifies the
complete ISO against the source with only those explicit changes permitted,
then decrypts and compares the replacement again before publishing the output.
Game code, voice archives, graphics and unselected music remain unchanged.

Only the two verified Japanese executable versions are accepted. Other disc
versions and executables need separate validation. Physical PSP testing is
pending. This feature is part of the desktop Music tab; Android music tools
are outside the current Android preview scope.

PGD format references are PPSSPP's `ext/libkirk/amctrl.c` by tpu and
`ext/libkirk/kirk_engine.c` by Draan and contributors. The implementation uses
the application's existing cryptography dependency; no game keys, game music,
game executables or PPSSPP executable are distributed with this feature.
