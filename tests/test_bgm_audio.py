"""Generated tones only; exercise the real offline decoder and encoder when bundled."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

from retro_trans import bgm_audio, mx_bgm, z2_bgm
from retro_trans.core import Cancelled, PatchError
from test_mx_bgm import audio, fixture

FIXTURES = Path(__file__).parent/'fixtures/bgm-audio'


class AudioSafetyTests(unittest.TestCase):
    def test_missing_or_tampered_engine_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(bgm_audio, 'native_root', return_value=Path(folder)):
            with self.assertRaisesRegex(PatchError, 'missing or damaged'):
                bgm_audio.engines()
            (Path(folder)/'manifest.json').write_text('{"schema_version":1,"sha256":{"../bad":"bad"}}')
            with self.assertRaises(PatchError):
                bgm_audio.engines()

    def test_cancel_terminates_owned_converter_promptly(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)/'later'
            script = Path(folder)/'wait.py'
            script.write_text('import time, pathlib\ntime.sleep(2)\npathlib.Path('+repr(str(output))+').touch()\n')
            event = threading.Event()
            timer = threading.Timer(.15, event.set)
            timer.start()
            started = time.monotonic()
            try:
                with self.assertRaises(Cancelled):
                    bgm_audio.run([sys.executable, script], output, 100, 'Waiting', event)
            finally:
                timer.cancel()
            self.assertLess(time.monotonic()-started, 1.5)
            self.assertFalse(output.exists())

    def test_conversion_failure_cleans_workspace_and_preserves_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root/'source.iso'; fixture(source)
            music = root/'broken.mp3'; music.write_bytes(b'not audio')
            before = source.read_bytes()
            with patch.object(bgm_audio, 'convert', side_effect=PatchError('Decoder failed')):
                with self.assertRaisesRegex(PatchError, 'Decoder failed'):
                    mx_bgm.replace(source, 81, music, root/'output.iso')
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ['broken.mp3', 'source.iso'])

    def test_prepared_atrac_needs_no_converter_even_with_wav_extension(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root/'source.iso'; fixture(source)
            music = root/'prepared.wav'; music.write_bytes(audio(blocks=4))
            with patch.object(bgm_audio, 'engines', side_effect=AssertionError('Should not encode')):
                mx_bgm.replace(source, 81, music, root/'output.iso')


@unittest.skipUnless((bgm_audio.native_root()/'manifest.json').is_file(), 'Build native audio tools first')
class NativeAudioTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        source = self.root/'source.iso'; fixture(source)
        self.track = mx_bgm.inspect(source).track(81)

    def test_z2_conversion_uses_plus_and_preserves_duration_and_loop_samples(self):
        for extension in ('wav', 'mp3', 'flac'):
            with self.subTest(extension=extension):
                folder = self.root/extension; folder.mkdir()
                converted = bgm_audio.convert_plus(FIXTURES/('tone.'+extension), 1024*1024, folder)
                raw = converted.read_bytes()
                info = z2_bgm.riff(lambda p, n: raw[p:p+n], 0, len(raw))
                self.assertEqual(info.format, (0xfffe, 2, 44100, 2048))
                self.assertEqual(info.delay, 4280)
                self.assertGreater(info.samples, 0)
                track = z2_bgm.Track(1, 0, 1024*1024, info)
                data = mx_bgm.prepare_audio(converted, track, 'whole', parse=z2_bgm.riff)
                self.assertEqual(z2_bgm.riff(lambda p, n: data[p:p+n], 0, len(data)).loop, (0, info.samples))

    def test_z2_refuses_song_that_cannot_fit_without_truncation(self):
        with self.assertRaisesRegex(PatchError, 'too long'):
            bgm_audio.convert_plus(FIXTURES/'tone.wav', 2048, self.root)
        self.assertFalse((self.root/'encoded.at3').exists())

    def test_common_formats_and_video_audio_use_real_converters(self):
        files = sorted(p for p in FIXTURES.iterdir() if p.name.startswith('tone.'))
        self.assertGreaterEqual(len(files), 13)
        for file in files:
            with self.subTest(format=file.suffix):
                data = mx_bgm.prepare_input(file, replace(self.track, slot_bytes=65536), self.root, loop='whole')
                info = mx_bgm.riff(lambda p, n: data[p:p+n], 0, len(data))
                self.assertEqual(info.format, self.track.audio.format)
                self.assertEqual(info.loop, (0, info.samples))
                self.assertGreater(info.samples, 1000)

    def test_all_three_track_block_sizes(self):
        for alignment in (192, 304, 384):
            with self.subTest(alignment=alignment):
                track = replace(self.track, audio=replace(self.track.audio, alignment=alignment))
                data = mx_bgm.prepare_input(FIXTURES/'tone.wav', track, self.root, loop='custom',
                                            loop_start=200, loop_end=2000)
                info = mx_bgm.riff(lambda p, n: data[p:p+n], 0, len(data))
                self.assertEqual(info.alignment, alignment)
                self.assertEqual(info.loop, (200, 2000))
                self.assertEqual(info.samples, 3528)

    def test_mp3_to_verified_iso_and_source_preservation(self):
        source = self.root/'source.iso'
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        replacement = self.root/'音楽 with spaces.mp3'
        replacement.write_bytes((FIXTURES/'tone.mp3').read_bytes())
        result = mx_bgm.replace(source, 81, replacement, self.root/'result.iso', loop='whole')
        self.assertEqual(result['source_sha256'], before)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)
        self.assertIsNotNone(mx_bgm.inspect(result['output']).track(81).audio.loop)
        self.assertFalse(list(self.root.glob('.retro-*')))

    def test_long_audio_is_rejected_without_truncation_or_leftovers(self):
        long = self.root/'long.wav'
        with wave.open(str(long), 'wb') as stream:
            stream.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
            stream.writeframes(bytes(44100*4*2))
        with self.assertRaisesRegex(PatchError, 'too long|too large'):
            mx_bgm.replace(self.root/'source.iso', 81, long, self.root/'output.iso')
        self.assertFalse((self.root/'output.iso').exists())
        self.assertFalse(list(self.root.glob('.retro-*')))

    def test_corrupt_media_and_cancel_leave_no_output(self):
        bad = self.root/'bad.mp3'; bad.write_bytes(b'not an MP3')
        with self.assertRaisesRegex(PatchError, 'conversion failed'):
            mx_bgm.replace(self.root/'source.iso', 81, bad, self.root/'output.iso')
        cancel = threading.Event()
        def progress(message, fraction):
            if 'Converting audio' in message:
                cancel.set()
        with self.assertRaises(Cancelled):
            mx_bgm.replace(self.root/'source.iso', 81, FIXTURES/'tone.mp3', self.root/'output.iso',
                           cancel=cancel, progress=progress)
        self.assertFalse((self.root/'output.iso').exists())
        self.assertFalse(list(self.root.glob('.retro-*')))

    def test_existing_output_is_never_replaced(self):
        output = self.root/'existing.iso'; output.write_bytes(b'keep')
        with patch.object(bgm_audio, 'engines', side_effect=AssertionError('Must refuse before converting')):
            with self.assertRaises(PatchError):
                mx_bgm.replace(self.root/'source.iso', 81, FIXTURES/'tone.mp3', output)
        self.assertEqual(output.read_bytes(), b'keep')
