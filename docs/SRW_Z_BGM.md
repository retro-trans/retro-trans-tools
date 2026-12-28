# SRW Z custom music (experimental)

Use **Music** → choose an SRW Z ISO → **Load tracks** → choose a track and audio file → choose a new ISO filename → **Replace music**.

Supported editions are Original (`SLPS-25887`) and PlayStation 2 Best (`SLPS-73270`), with the verified original sound-driver revision, including English ISOs retaining it. Z Special Disc and Z3 are different games and are rejected. CHDs must be extracted through the app's existing prompted extraction first.

- Tracks 0–99 are music banks. Track 100 is a short cue; game scripts can stop cues early. The silent dummy bank is hidden.
- WAV, MP3, FLAC and the other formats supported by the bundled decoder convert offline to **44,100 Hz mono PS2 ADPCM**. Maximum input duration is 30 minutes. Songs stream from appended disc data instead of fitting into the old instrument-bank allocation.
- Whole-track, no-loop and custom-time loops are available. Custom boundaries are rounded to 28-sample ADPCM blocks. “Keep file loop” uses no loop for PS2; container loop tags are not imported.
- This initial version accepts **one replacement per clean ISO**. To change the selection, start again from the clean ISO. Already customized or unknown sound modules are refused.
- Extract produces a ZIP containing the original `.sq`, `.hd` and `.bd` bank; it does not render the original sequenced song into a WAV.

**Keep your clean ISO.** A custom-music ISO, including its playback-code changes, cannot receive normal translation updates. Apply future translations to the clean copy, then reapply the music. The app warns before creation, preserves the source and refuses existing output filenames.

The writer verifies all original bytes against the source, allowing only the selected sequence/header, sound-module extent records, game loading index, module allocation constant and ISO volume size to change. It verifies appended audio and adapter bytes before publishing the new file. Original voices, translation assets and other music bytes remain unchanged. Cancellation and failed verification remove only the generated workspace.

CLI:

```sh
python launch.py --srw-z-bgm-replace game.iso --track 0 --audio song.flac --output game-custom.iso --loop whole
```

The generated adapter and encoder have automated tests. An isolated PCSX2 Sound Select test played a 64-second replacement beyond the streaming buffer, through its full loop, and returned to original music. Audio capture confirmed all eight test tones in order; five buffer refills completed without underruns or read errors. The test used a RAM-only selection-table remap to expose the selected bank in the copied test save; the generated bank and playback code were loaded normally from the output ISO.

Physical PS2 hardware and extended battle playback have not been validated, so support remains experimental. No game data is bundled. Validation details are recorded in `docs/builds/srw-z-music-2026-12-05.json`.
