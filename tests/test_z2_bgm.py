"""Synthetic Z2/PGD fixtures; no copyrighted game audio or executable data."""
import hashlib
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from retro_trans import mx_bgm, z2_bgm, psp_pgd, game_bgm
from retro_trans.core import PatchError, Cancelled
from tests.test_mx_bgm import audio, both, directory_record


def pgd(data):
    version, key = bytes(range(16)), bytes(range(16, 32))
    header = bytearray(144)
    header[:16] = b'\x00PGD'+struct.pack('<III', 1, 1, 0)
    header[16:32] = bytes(range(32, 48))
    descriptor = key+struct.pack('<IIII', 0, len(data), 1024, 144)+bytes(16)
    header[48:96] = psp_pgd.crypt(descriptor, header[16:32], version)
    encrypted = psp_pgd.crypt(data+bytes(-len(data) % 16), key, version)
    table = b''.join(psp_pgd.mac(encrypted[i:i+1024], version) for i in range(0, len(encrypted), 1024))
    header[96:112] = psp_pgd.mac(table, version)
    header[112:128] = psp_pgd.mac(header[:112], version)
    header[128:144] = psp_pgd.mac(header[:128], psp_pgd.FIXED_KEYS[0])
    return bytes(header)+encrypted+table


def plus_audio(blocks=8):
    fmt = struct.pack('<HHIIHHHHI', 0xfffe, 2, 44100, 8096, 376, 0, 34, 2048, 3)
    fmt += bytes.fromhex('bfaa23e958cb7144a119fffa01e4ce62')+bytes(12)
    body = b'WAVEfmt '+struct.pack('<I', 52)+fmt
    body += b'fact'+struct.pack('<4I', 12, (blocks-2)*2048, 184, 232)
    body += b'data'+struct.pack('<I', 376*blocks)+bytes(376*blocks)
    return b'RIFF'+struct.pack('<I', len(body))+body


def fixture(path, disc_id='ULJS00379'):
    songs = (plus_audio(), audio(blocks=12), plus_audio())
    plain = b''.join(s+bytes(-len(s) % 16) for s in songs)
    layout, pos = [], 0
    for song in songs:
        layout.append((pos, len(song))); pos += (len(song)+15)//16*16
    keys, values, entries = bytearray(), bytearray(), bytearray()
    for key, value in (('DISC_ID', disc_id), ('DISC_VERSION', '1.01')):
        encoded = value.encode()+b'\0'
        entries += struct.pack('<HHIII', len(keys), 0x204, len(encoded), len(encoded), len(values))
        keys += key.encode()+b'\0'; values += encoded
    sfo = struct.pack('<5I', 0x46535000, 0x101, 52, 52+len(keys), 2)+entries+keys+values
    executable = b'synthetic code signature'
    payload = {'/UMD_DATA.BIN': (disc_id[:4]+'-'+disc_id[4:]+'|SYNTHETIC').encode(),
               '/PSP_GAME/PARAM.SFO': sfo, '/PSP_GAME/SYSDIR/EBOOT.BIN': executable,
               z2_bgm.ARCHIVE: pgd(plain), '/PSP_GAME/USRDIR/SENTINEL.BIN': b'voice/artwork sentinel'}
    dirs = {'': 20*2048, '/PSP_GAME': 21*2048, '/PSP_GAME/INSDIR': 22*2048,
            '/PSP_GAME/SYSDIR': 23*2048, '/PSP_GAME/USRDIR': 24*2048}
    files, end = {}, 26*2048
    for name, data in payload.items():
        files[name] = (end, data); end += mx_bgm.rounded(len(data))
    output = bytearray(end)
    for location, data in files.values():
        output[location:location+len(data)] = data
    for name, location in dirs.items():
        contents = directory_record(b'\0', location, 2048, True)
        contents += directory_record(b'\1', dirs.get(name.rsplit('/', 1)[0], location), 2048, True)
        for child, address in dirs.items():
            if child and child.rsplit('/', 1)[0] == name:
                contents += directory_record(child.rsplit('/', 1)[1].encode(), address, 2048, True)
        for child, (address, data) in files.items():
            if child.rsplit('/', 1)[0] == name:
                contents += directory_record(child.rsplit('/', 1)[1].encode()+b';1', address, len(data))
        output[location:location+len(contents)] = contents
    pvd = bytearray(2048)
    pvd[:7] = b'\x01CD001\x01'; pvd[80:88] = both(len(output)//2048)
    pvd[120:124] = both(1, 2); pvd[124:128] = both(1, 2); pvd[128:132] = both(2048, 2)
    pvd[132:140] = both(10); pvd[140:144] = struct.pack('<I', 18); pvd[148:152] = struct.pack('>I', 19)
    pvd[156:190] = directory_record(b'\0', dirs[''], 2048, True)
    output[16*2048:17*2048] = pvd
    output[17*2048:17*2048+7] = b'\xffCD001\x01'
    path.write_bytes(output)
    profile = ('Synthetic Z2', 3, len(plain), z2_bgm.sha256(executable),
               z2_bgm.sha256(b''.join(struct.pack('<II', *item) for item in layout)))
    return profile, songs, files


class PgdTests(unittest.TestCase):
    def test_random_access_and_authenticated_replacement_across_block_boundaries(self):
        plain = bytes(range(251))*31
        original = pgd(plain)
        archive = psp_pgd.Archive(lambda p, n: original[p:p+n], mx_bgm.Extent(0, len(original)))
        self.assertEqual(archive.read(999, 3001), plain[999:4000])
        edited = bytearray(original)
        for offset, data in archive.changes(1001, b'replacement'*199):
            edited[offset:offset+len(data)] = data
        reopened = psp_pgd.Archive(lambda p, n: edited[p:p+n], mx_bgm.Extent(0, len(edited)))
        expected = bytearray(plain); expected[1001:1001+2189] = b'replacement'*199
        self.assertEqual(reopened.read(0, len(expected)), expected)
        self.assertEqual(len(edited), len(original))
        self.assertEqual(reopened.version_key, archive.version_key)

    def test_header_table_and_data_corruption_and_truncation_are_rejected(self):
        original = pgd(bytes(range(256))*12)
        for offset in (8, 40, 144+100, len(original)-1):
            damaged = bytearray(original); damaged[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(PatchError):
                archive = psp_pgd.Archive(lambda p, n: damaged[p:p+n], mx_bgm.Extent(0, len(damaged)))
                archive.read(0, 2048)
        with self.assertRaises(PatchError):
            psp_pgd.Archive(lambda p, n: original[p:p+n], mx_bgm.Extent(0, len(original)-16))


class Z2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'original.iso'
        self.profile, self.songs, self.files = fixture(self.source)
        self.patcher = patch.dict(z2_bgm.PROFILES, {'ULJS00379': self.profile, 'ULJS00460': self.profile})
        self.patcher.start(); self.addCleanup(self.patcher.stop)
        self.music = self.root/'input.at3'; self.music.write_bytes(plus_audio(blocks=4))
        self.output = self.root/'custom.iso'

    def test_both_disc_ids_dispatch_and_extract(self):
        for disc in ('ULJS00379', 'ULJS00460'):
            fixture(self.source, disc)
            image = game_bgm.inspect(self.source)
            self.assertIs(game_bgm.backend(image), z2_bgm)
            self.assertEqual(len(image.tracks), 3)
            output = self.root/(disc+'.at3')
            z2_bgm.extract(self.source, 1, output, expected=image)
            self.assertEqual(output.read_bytes(), self.songs[0])

    def test_replacement_keeps_slot_lengths_and_every_unrelated_iso_byte(self):
        before = self.source.read_bytes(); image = z2_bgm.inspect(self.source)
        result = z2_bgm.replace(self.source, 1, self.music, self.output, expected=image, loop='whole')
        self.assertEqual(self.source.read_bytes(), before)
        after = self.output.read_bytes(); start = image.archive.offset; end = start+image.archive.size
        self.assertEqual(after[:start], before[:start]); self.assertEqual(after[end:], before[end:])
        reopened = z2_bgm.inspect(self.output)
        self.assertEqual(reopened.tracks[1:], image.tracks[1:])
        self.assertEqual(reopened.track(1).audio.size, image.track(1).audio.size)
        self.assertEqual(reopened.track(1).audio.loop, (0, 4096))
        self.assertEqual(result['output_sha256'], hashlib.sha256(after).hexdigest())
        # Every unselected plaintext byte, including blocks shared with a slot, stays unchanged.
        def archive(data):
            return psp_pgd.Archive(lambda p, n: data[p:p+n], image.archive)
        a, b = archive(before), archive(after)
        tail = image.track(1).slot_bytes
        self.assertEqual(a.read(tail, a.size-tail), b.read(tail, b.size-tail))
        # Repeated edits must preserve the earlier music and archive geometry.
        second = self.root/'second.iso'
        z2_bgm.replace(self.output, 2, self.music, second, loop='none')
        twice = z2_bgm.inspect(second)
        self.assertEqual(twice.track(1), reopened.track(1))
        self.assertIsNone(twice.track(2).audio.loop)

    def test_direct_plus_audio_loop_and_reextract(self):
        self.music.write_bytes(plus_audio())
        z2_bgm.replace(self.source, 1, self.music, self.output, loop='none')
        extracted = self.root/'extracted.at3'
        z2_bgm.extract(self.output, 1, extracted)
        self.assertEqual(extracted.read_bytes(), self.music.read_bytes())

    def test_extracted_padded_music_can_gain_a_loop_without_exceeding_slot(self):
        z2_bgm.replace(self.source, 1, self.music, self.output, loop='none')
        extracted = self.root/'extracted.at3'
        z2_bgm.extract(self.output, 1, extracted)
        second = self.root/'looped.iso'
        z2_bgm.replace(self.source, 1, extracted, second, loop='whole')
        self.assertEqual(z2_bgm.inspect(second).track(1).audio.loop, (0, 4096))

    def test_atrac3_is_converted_instead_of_sent_to_plus_only_game(self):
        self.music.write_bytes(audio(blocks=4, alignment=192))
        with patch.object(z2_bgm.bgm_audio, 'convert_plus', side_effect=PatchError('converter selected')):
            with self.assertRaisesRegex(PatchError, 'converter selected'):
                z2_bgm.replace(self.source, 1, self.music, self.output)
        self.assertFalse(self.output.exists())

    def test_changed_source_unknown_executable_bad_layout_and_existing_output(self):
        image = z2_bgm.inspect(self.source)
        self.output.write_bytes(b'preserve')
        with self.assertRaises(PatchError):
            z2_bgm.replace(self.source, 1, self.music, self.output)
        self.assertEqual(self.output.read_bytes(), b'preserve')
        other = self.root/'other.iso'
        before = self.source.read_bytes()
        damaged = bytearray(before); damaged[self.files['/PSP_GAME/SYSDIR/EBOOT.BIN'][0]] ^= 1
        self.source.write_bytes(damaged)
        with self.assertRaisesRegex(PatchError, 'executable'):
            z2_bgm.replace(self.source, 1, self.music, other)
        self.source.write_bytes(before)
        with self.assertRaisesRegex(PatchError, 'changed since'):
            z2_bgm.replace(self.source, 1, self.music, other, expected=image)
        with patch.dict(z2_bgm.PROFILES, {'ULJS00379': self.profile[:-1]+('0'*64,)}):
            with self.assertRaisesRegex(PatchError, 'positions'):
                z2_bgm.inspect(self.source)
        self.assertFalse(other.exists())

    def test_audio_archive_alias_is_rejected_before_any_edit(self):
        data = bytearray(self.source.read_bytes())
        start, raw = self.files[z2_bgm.ARCHIVE]
        marker = b'SENTINEL.BIN;1'
        record = data.index(marker)-33
        data[record+2:record+10] = both(start//2048)
        data[record+10:record+18] = both(len(raw))
        self.source.write_bytes(data)
        with self.assertRaisesRegex(PatchError, 'shares an ISO allocation'):
            z2_bgm.replace(self.source, 1, self.music, self.output)
        self.assertFalse(self.output.exists())

    def test_cancel_no_space_corruption_and_failure_leave_no_output(self):
        event = threading.Event(); event.set()
        with self.assertRaises(Cancelled):
            z2_bgm.replace(self.source, 1, self.music, self.output, cancel=event)
        usage = type('Usage', (), {'free': 0})()
        with patch.object(z2_bgm.shutil, 'disk_usage', return_value=usage), self.assertRaisesRegex(PatchError, 'space'):
            z2_bgm.replace(self.source, 1, self.music, self.output)
        with patch.object(mx_bgm, '_verify_copy', side_effect=PatchError('verification failed')):
            with self.assertRaises(PatchError):
                z2_bgm.replace(self.source, 1, self.music, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob('.retro-*')))


if __name__ == '__main__':
    unittest.main()
