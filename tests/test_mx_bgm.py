"""Generated ISO/audio metadata fixtures only; no game music or game data."""
import hashlib
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from retro_trans import mx_bgm as bgm
from retro_trans.core import Cancelled, PatchError


def both(value, width=4):
    return value.to_bytes(width, 'little')+value.to_bytes(width, 'big')


def directory_record(name, offset, size, directory=False):
    length = 33+len(name)+(len(name) % 2 == 0)
    data = bytearray(length)
    data[0] = length
    data[2:10] = both(offset//2048)
    data[10:18] = both(size)
    data[25] = 2 if directory else 0
    data[28:32] = both(1, 2)
    data[32] = len(name)
    data[33:33+len(name)] = name
    return bytes(data)


def audio(blocks=8, alignment=384, channels=2, codec=0x270, loop=False):
    def chunk(tag, content):
        return tag+struct.pack('<I', len(content))+content+(b'\0' if len(content) & 1 else b'')
    fmt = struct.pack('<HHIIHHH', codec, channels, 44100, round(alignment*44100/1024), alignment, 0, 14)
    fmt += struct.pack('<7H', 1, 0x1000, 0, 0, 0, 1, 0)
    chunks = chunk(b'fmt ', fmt)+chunk(b'fact', struct.pack('<II', (blocks-1)*1024, 1024))
    if loop:
        chunks += chunk(b'smpl', struct.pack('<15I', 0, 0, 22676, 60, 0, 0, 0, 1, 0, 0, 0, 1024, blocks*1024-1, 0, 0))
    chunks += chunk(b'data', bytes((i*31 % 256 for i in range(blocks*alignment))))
    return b'RIFF'+struct.pack('<I', len(chunks)+4)+b'WAVE'+chunks


def fixture(path, shifted=False):
    sector = 2048
    db = bytearray(bgm.ROWS+86*16)
    struct.pack_into('<4s7I', db, bgm.TABLE, b'SSTM', 1, 2, 32, 32, 86, 32+86*16, 328)
    struct.pack_into('<4sII', db, 0x1b330c, b'Bgm ', 1388, 86)
    struct.pack_into('<4sIII', db, 0x1b3878, b'Strg', 16, 1, 0x80000000 if shifted else 12)
    for i in range(86):
        struct.pack_into('<4I', db, bgm.ROWS+i*16, 0, 0xffffffff, 0, 0)
    wave = audio()
    stream = bytearray()
    for i in list(range(1, 79))+[81]:
        struct.pack_into('<4I', db, bgm.ROWS+i*16, 1, len(stream), len(wave), i+100)
        stream += wave+bytes(bgm.rounded(len(wave))-len(wave))
    voice = len(stream)
    raw = audio(blocks=2, alignment=280, channels=1, codec=0xfffe)
    stream += raw+bytes(bgm.rounded(len(raw))-len(raw))
    key, value = b'DISC_ID\0', b'ULJS00041\0'
    sfo = struct.pack('<5I', 0x46535000, 0x101, 36, 36+len(key), 1)
    sfo += struct.pack('<HHIII', 0, 0x204, len(value), len(value), 0)+key+value
    offset = (40 if shifted else 25)*sector
    files = {}
    for name, data in (('/UMD_DATA.BIN', b'ULJS-00041|SYNTHETIC'), ('/PSP_GAME/PARAM.SFO', sfo),
                       ('/PSP_GAME/USRDIR/OPWND.BIN', b'generated footer sentinel'),
                       ('/PSP_GAME/USRDIR/IM_ADD.BIN', b'generated artwork sentinel'),
                       (bgm.DATABASE, bytes(db)), (bgm.ARCHIVE, bytes(stream))):
        files[name] = (offset, data)
        offset += bgm.rounded(len(data))
    output = bytearray(offset)
    for _, (offset, data) in files.items():
        output[offset:offset+len(data)] = data
    dirs = {'': 20*sector, '/PSP_GAME': 21*sector, '/PSP_GAME/USRDIR': 22*sector}
    records = {}
    for parent, location in dirs.items():
        parent_location = dirs.get(parent.rsplit('/', 1)[0], location)
        data = directory_record(b'\0', location, sector, True)+directory_record(b'\1', parent_location, sector, True)
        for name, child in dirs.items():
            if name and name.rsplit('/', 1)[0] == parent:
                data += directory_record(name.rsplit('/', 1)[1].encode('ascii'), child, sector, True)
        for name, (start, content) in files.items():
            if name.rsplit('/', 1)[0] == parent:
                records[name] = location+len(data)
                data += directory_record(name.rsplit('/', 1)[1].encode('ascii')+b';1', start, len(content))
        output[location:location+len(data)] = data
    pvd = bytearray(sector)
    pvd[:7] = b'\x01CD001\x01'
    pvd[80:88] = both(len(output)//sector)
    pvd[120:124] = both(1, 2); pvd[124:128] = both(1, 2); pvd[128:132] = both(sector, 2)
    pvd[132:140] = both(10)
    pvd[140:144] = (18).to_bytes(4, 'little'); pvd[148:152] = (19).to_bytes(4, 'big')
    pvd[156:190] = directory_record(b'\0', dirs[''], sector, True)
    output[16*sector:17*sector] = pvd
    output[17*sector:17*sector+7] = b'\xffCD001\x01'
    path.write_bytes(output)
    return dict(files=files, records=records, voice=voice, audio=wave)


class BgmTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'source.iso'
        self.layout = fixture(self.source)
        self.replacement = self.root/'tone.at3'
        self.replacement.write_bytes(audio(blocks=4, loop=True))
        self.output = self.root/'custom.iso'

    def edit(self, offset, content):
        with self.source.open('r+b') as stream:
            stream.seek(offset); stream.write(content)

    def test_original_and_relocated_overflow_names_open_without_title_resolution(self):
        first = bgm.inspect(self.source)
        self.assertEqual(len(first.tracks), 79)
        self.assertEqual(first.track(1).row[1], 0)
        self.assertIsNone(first.track(0))
        second = self.root/'english.iso'; fixture(second, shifted=True)
        translated = bgm.inspect(second)
        self.assertNotEqual(first.archive.offset, translated.archive.offset)
        self.assertEqual(first.tracks, translated.tracks)

    def test_extract_and_replace_change_only_slot_and_length_in_both_layouts(self):
        for shifted in (False, True):
            with self.subTest(shifted=shifted):
                fixture(self.source, shifted)
                before = self.source.read_bytes()
                image = bgm.inspect(self.source); track = image.track(81)
                destination = self.root/('extract-'+str(shifted)+'.at3')
                bgm.extract(self.source, 81, destination, expected=image)
                self.assertEqual(destination.read_bytes(), audio())
                output = self.root/('custom-'+str(shifted)+'.iso')
                result = bgm.replace(self.source, 81, self.replacement, output, expected=image)
                after = bytearray(before)
                start = image.archive.offset+track.row[1]
                raw = self.replacement.read_bytes()
                after[start:start+track.slot_bytes] = raw+bytes(track.slot_bytes-len(raw))
                struct.pack_into('<I', after, image.database.offset+bgm.ROWS+81*16+8, len(raw))
                self.assertEqual(output.read_bytes(), after)
                self.assertEqual(self.source.read_bytes(), before)
                self.assertEqual(result['output_sha256'], hashlib.sha256(after).hexdigest())
                self.assertEqual(result['source_sha256'], hashlib.sha256(before).hexdigest())
                self.assertEqual(bgm.inspect(output).track(81).row, (1, track.row[1], len(raw), track.row[3]))

    def test_loop_metadata_preserves_encoder_samples_and_delay(self):
        track = bgm.inspect(self.source).track(81)
        for mode, points, expected in (('keep', {}, (0, 3072)), ('none', {}, None),
                ('whole', {}, (0, 3072)), ('custom', dict(loop_start=100, loop_end=2000), (100, 2000))):
            with self.subTest(mode=mode):
                data = bgm.prepare_audio(self.replacement, track, mode, **points)
                info = bgm.riff(lambda p, n: data[p:p+n], 0, len(data))
                self.assertEqual((info.samples, info.delay, info.loop), (3072, 1024, expected))
        with self.assertRaises(PatchError):
            bgm.prepare_audio(self.replacement, track, 'custom', 0, 3073)

    def test_unknown_disc_and_broken_directory_and_audio_metadata_rejected(self):
        db = self.layout['files'][bgm.DATABASE][0]
        archive = self.layout['files'][bgm.ARCHIVE][0]
        bad = [(self.layout['files']['/UMD_DATA.BIN'][0], b'OTHER-0000'),
               (16*2048, b'notISO'), (16*2048+84, bytes(4)),
               (db+bgm.TABLE, b'FAIL'), (db+bgm.TABLE+20, struct.pack('<I', 85)),
               (db+bgm.ROWS+16+8, struct.pack('<I', 5000)),
               (archive+4, struct.pack('<I', 0xffffffff)), (archive+8, b'XXXX')]
        clean = self.source.read_bytes()
        for offset, data in bad:
            with self.subTest(offset=offset):
                self.source.write_bytes(clean); self.edit(offset, data)
                with self.assertRaises(PatchError):
                    bgm.replace(self.source, 81, self.replacement, self.output)
                self.assertFalse(self.output.exists())

    def test_shared_overlapping_and_voice_slots_rejected(self):
        db = self.layout['files'][bgm.DATABASE][0]
        for offset in (0, 2048, self.layout['voice'], 0xfffff000):
            with self.subTest(offset=offset):
                fixture(self.source)
                self.edit(db+bgm.ROWS+2*16+4, struct.pack('<I', offset))
                with self.assertRaises(PatchError):
                    bgm.inspect(self.source)

    def test_target_file_alias_rejected(self):
        record = self.layout['records']['/PSP_GAME/USRDIR/OPWND.BIN']
        archive, data = self.layout['files'][bgm.ARCHIVE]
        self.edit(record+2, both(archive//2048)); self.edit(record+10, both(len(data)))
        with self.assertRaisesRegex(PatchError, 'shares an ISO allocation'):
            bgm.inspect(self.source)

    def test_unchanged_file_alias_is_allowed_but_partial_overlap_is_not(self):
        record = self.layout['records']['/PSP_GAME/USRDIR/IM_ADD.BIN']
        offset, data = self.layout['files']['/PSP_GAME/USRDIR/OPWND.BIN']
        self.edit(record+2, both(offset//2048)); self.edit(record+10, both(len(data)))
        self.assertEqual(len(bgm.inspect(self.source).tracks), 79)
        self.edit(record+10, both(5000))
        with self.assertRaisesRegex(PatchError, 'Overlapping'):
            bgm.inspect(self.source)

    def test_offset_zero_track_can_be_replaced_and_inactive_row_stays_unchanged(self):
        image = bgm.inspect(self.source)
        bgm.replace(self.source, 1, self.replacement, self.output)
        output = bgm.inspect(self.output)
        self.assertEqual(output.track(1).row[1], 0)
        self.assertIsNone(output.track(0))
        with self.output.open('rb') as stream:
            stream.seek(image.archive.offset)
            self.assertEqual(stream.read(self.replacement.stat().st_size), self.replacement.read_bytes())

    def test_bad_fact_and_loop_chunks_are_rejected(self):
        original = self.replacement.read_bytes()
        for position, value in ((60, 0), (64, 0xffff), (68+8+7*4, 2),
                                (68+8+10*4, 1), (68+8+12*4, 0xffffffff)):
            with self.subTest(position=position):
                invalid = bytearray(original); struct.pack_into('<I', invalid, position, value)
                self.replacement.write_bytes(invalid)
                with self.assertRaises(PatchError):
                    bgm.replace(self.source, 81, self.replacement, self.output)
                self.assertFalse(self.output.exists())

    def test_oversized_and_incompatible_audio_fail_before_copy(self):
        for data in (audio(blocks=20), audio(alignment=192, blocks=4), audio(codec=1, blocks=4),
                     audio(blocks=4)+b'extra', b'RIFF'+bytes(20)):
            with self.subTest(size=len(data)):
                self.replacement.write_bytes(data)
                with patch('retro_trans.mx_bgm.tempfile.TemporaryDirectory') as stage, self.assertRaises(PatchError):
                    bgm.replace(self.source, 81, self.replacement, self.output)
                stage.assert_not_called()
        with self.assertRaises(PatchError):
            bgm.extract(self.source, 0, self.root/'unused.at3')

    def test_existing_outputs_and_input_aliases_preserved(self):
        self.output.write_bytes(b'existing output')
        with self.assertRaises(PatchError):
            bgm.replace(self.source, 81, self.replacement, self.output)
        self.assertEqual(self.output.read_bytes(), b'existing output')
        with self.assertRaises(PatchError):
            bgm.replace(self.source, 81, self.replacement, self.source)
        with self.assertRaises(PatchError):
            bgm.extract(self.source, 81, self.source)

    def test_insufficient_space_cancel_and_failed_verification_leave_no_output(self):
        with patch('retro_trans.mx_bgm.shutil.disk_usage', return_value=type('Usage', (), {'free': 0})()):
            with self.assertRaisesRegex(PatchError, 'free space'):
                bgm.replace(self.source, 81, self.replacement, self.output)
        event = threading.Event()
        def cancel(message, fraction):
            if message == 'Copying the original ISO':
                event.set()
        with self.assertRaises(Cancelled):
            bgm.replace(self.source, 81, self.replacement, self.output, cancel=event, progress=cancel)
        with patch('retro_trans.mx_bgm._verify_copy', side_effect=PatchError('injected verification failure')):
            with self.assertRaisesRegex(PatchError, 'verification failure'):
                bgm.replace(self.source, 81, self.replacement, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob('.retro-bgm-*')))

    def test_mutation_after_listing_and_during_copy_is_rejected(self):
        image = bgm.inspect(self.source)
        self.edit(100, b'changed')
        with self.assertRaisesRegex(PatchError, 'changed since listing'):
            bgm.extract(self.source, 81, self.root/'music.at3', expected=image)
        fired = False
        def mutate(message, fraction):
            nonlocal fired
            if message == 'Copying the original ISO' and not fired:
                fired = True
                before = self.source.stat()
                self.edit(100, b'altered')
                os.utime(self.source, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(PatchError, 'verification failed|original ISO changed'):
            bgm.replace(self.source, 81, self.replacement, self.output, progress=mutate)
        self.assertFalse(self.output.exists())

    def test_cancel_and_corrupt_output_during_verification_preserve_source(self):
        original = self.source.read_bytes()
        event = threading.Event()
        def cancel(message, fraction):
            if message == 'Verifying the complete ISO':
                event.set()
        with self.assertRaises(Cancelled):
            bgm.replace(self.source, 81, self.replacement, self.output, cancel=event, progress=cancel)
        verify = bgm._verify_copy
        def corrupt(source, temporary, *args):
            with temporary.open('r+b') as stream:
                stream.seek(100); stream.write(b'accidental artwork change')
            return verify(source, temporary, *args)
        with patch('retro_trans.mx_bgm._verify_copy', side_effect=corrupt):
            with self.assertRaisesRegex(PatchError, 'bytes outside'):
                bgm.replace(self.source, 81, self.replacement, self.output)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob('.retro-bgm-*')))

    def test_racing_output_creation_never_overwrites_it(self):
        def race(message, fraction):
            if message == 'Verifying the complete ISO' and fraction > .9:
                self.output.write_bytes(b'created by another program')
        with self.assertRaises(FileExistsError):
            bgm.replace(self.source, 81, self.replacement, self.output, progress=race)
        self.assertEqual(self.output.read_bytes(), b'created by another program')
        self.assertFalse(list(self.root.glob('.retro-bgm-*')))
