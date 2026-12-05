"""Generated ISO/module fixtures only; no game code or audio is distributed."""
import hashlib
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from retro_trans import game_bgm, mx_bgm, mx_ps2_bgm as bgm, mx_ps2_stream, ps2_bgm_audio, sony_ps2_bgm
from retro_trans.core import PatchError, Cancelled
from test_mx_bgm import both, directory_record


def driver():
    data = bytearray(135485)
    data[:7] = b'\x7fELF\x01\x01\x01'
    struct.pack_into('<I', data, 32, 134000); struct.pack_into('<H', data, 48, 13)
    rows = [(0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
            (0, 0x70000080, 0, 0, 116, 43, 0, 0, 4, 0),
            (0, 1, 6, 0, 160, 71456, 0, 0, 16, 0),
            (0, 9, 0, 0, 104220, 19296, 11, 2, 4, 8),
            (0, 1, 2, 71456, 71616, 5616, 0, 0, 16, 0),
            (0, 9, 0, 0, 123516, 288, 11, 4, 4, 8),
            (0, 1, 3, 77072, 77232, 1040, 0, 0, 16, 0),
            (0, 9, 0, 0, 123804, 408, 11, 6, 4, 8),
            (0, 8, 3, 78112, 78272, 462496, 0, 0, 16, 0),
            (0, 0x70000005, 0, 0, 78272, 25328, 0, 0, 4, 1),
            (0, 3, 0, 0, 103600, 100, 0, 0, 1, 0),
            (0, 2, 0, 0, 124212, 6112, 12, 192, 4, 16),
            (0, 3, 0, 0, 130324, 5161, 0, 0, 1, 0)]
    for i, row in enumerate(rows): struct.pack_into('<10I', data, 134000+i*40, *row)
    data[160+0x6bb8:160+0x6bc0] = bytes.fromhex('c8ffbd273400bfaf')
    return bytes(data)


def fixture(path):
    module, other = driver(), b'GENERATED DRIVER DEPENDENCY'
    dependencies = {name: hashlib.sha256(module if name == bgm.MODULE else other).hexdigest() for name in bgm.DEPENDENCIES}
    table, archive = bytearray(2832), bytearray()
    struct.pack_into('<3I', table, 0, 48, 86, 2800)
    sq, hd = sony_ps2_bgm.bank(1024, loop_channel=0)
    for track in range(86):
        start = len(archive)//2048
        struct.pack_into('<8I', table, 48+track*32, start, start+1, start+2, len(sq), len(hd), 1024, 480, 8192)
        for data in (sq, hd, bytes(1024)): archive += data+bytes(mx_bgm.rounded(len(data))-len(data))
    struct.pack_into('<8I', table, 2800, *([len(archive)//2048]*3), 48, 80, 1024, 0, 0)
    archive += b'VOICE SENTINEL'+bytes(2048-14)
    payloads = {'/SYSTEM.CNF': b'BOOT2 = cdrom0:\\SLPS_253.45;1\n', bgm.TABLE: bytes(table), bgm.ARCHIVE: bytes(archive)}
    payloads.update({name: module if name == bgm.MODULE else other for name in dependencies})
    position, files = 25*2048, {}
    for name, data in payloads.items():
        files[name] = (position, data); position += mx_bgm.rounded(len(data))
    image = bytearray(position)
    for offset, data in files.values(): image[offset:offset+len(data)] = data
    directories = {'': 20*2048, '/DATA': 21*2048, '/IRX': 22*2048}
    for parent, offset in directories.items():
        data = directory_record(b'\0', offset, 2048, True)+directory_record(b'\1', 20*2048, 2048, True)
        for child, pos in directories.items():
            if child and child.rsplit('/', 1)[0] == parent:
                data += directory_record(child.rsplit('/', 1)[1].encode(), pos, 2048, True)
        for name, (pos, content) in files.items():
            if name.rsplit('/', 1)[0] == parent:
                data += directory_record(name.rsplit('/', 1)[1].encode()+b';1', pos, len(content))
        image[offset:offset+len(data)] = data
    pvd = bytearray(2048); pvd[:7] = b'\x01CD001\x01'; pvd[8:40] = b'PLAYSTATION'.ljust(32, b' ')
    pvd[80:88] = both(len(image)//2048)
    for offset, value in ((120, 1), (124, 1), (128, 2048)): pvd[offset:offset+4] = both(value, 2)
    pvd[132:140] = both(10); pvd[140:144] = struct.pack('<I', 18); pvd[148:152] = struct.pack('>I', 19)
    pvd[156:190] = directory_record(b'\0', 20*2048, 2048, True)
    image[16*2048:17*2048] = pvd; image[17*2048:17*2048+7] = b'\xffCD001\x01'
    path.write_bytes(image)
    return dependencies


class MXTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.source = self.root/'mx.iso'
        deps = fixture(self.source)
        for p in (patch.dict(bgm.DEPENDENCIES, deps), patch.object(mx_ps2_stream, 'DRIVER_SHA256', deps[bgm.MODULE])):
            p.start(); self.addCleanup(p.stop)

    def test_load_dispatch_extract_and_all_86_tracks(self):
        image = game_bgm.inspect(self.source)
        self.assertIsInstance(image, bgm.Image); self.assertIs(game_bgm.backend(image), bgm)
        self.assertEqual(len(image.tracks), 86); self.assertEqual(image.track(47).label, 'Track 47')
        out = self.root/'track.zip'; bgm.extract(self.source, 50, out, expected=image)
        with zipfile.ZipFile(out) as z: self.assertEqual(z.read('music.bd'), bytes(1024))
        with self.assertRaises(PatchError): bgm.extract(self.source, 50, out)

    def test_full_copy_output_and_hook_reconstruction(self):
        image = bgm.inspect(self.source); original = self.source.read_bytes()
        audio = self.root/'tone.wav'; audio.write_bytes(b'fixture')
        body = bytes(64); prefix = ps2_bgm_audio.initial_ring(body, 0, len(body))
        output = self.root/'new.iso'
        with patch.object(ps2_bgm_audio, 'prepare', return_value=(body, prefix, 0, 64, 112)):
            result = bgm.replace(self.source, 50, audio, output, expected=image)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), result['output_sha256'])
        with output.open('rb') as f:
            iso = mx_bgm.Iso(f); module = iso.file(bgm.MODULE, 1024*1024)
            self.assertGreater(iso.files[bgm.MODULE].offset, len(original))
            a = mx_ps2_stream.adapter()
            self.assertEqual(struct.unpack_from('<I', module, 160+0x6bb8)[0], 0x08000000 | a['symbols']['bg_transfer']>>2)
            config = struct.unpack_from('<8I', module, 160+a['symbols']['config']+50*32)
            self.assertEqual(config, (image.track(50).samples.offset//2048, len(original)//2048,
                             (len(original)+len(prefix))//2048, 64, 0, 64, 0, 1))
        with self.assertRaisesRegex(PatchError, 'already customized'): bgm.inspect(output)
        with self.assertRaises(PatchError): bgm.replace(self.source, 50, audio, output)

    def test_changed_driver_and_overlapping_tracks_are_rejected(self):
        image = bgm.inspect(self.source)
        with self.source.open('r+b') as f: f.seek(image.module.offset+500); f.write(b'X')
        with self.assertRaisesRegex(PatchError, 'sound driver'): bgm.inspect(self.source)
        fixture(self.source)
        with self.source.open('r+b') as f:
            f.seek(image.table.offset+48+32); f.write(struct.pack('<I', 0))
        with self.assertRaisesRegex(PatchError, 'overlap'): bgm.inspect(self.source)

    def test_shared_cue_banks_are_not_selectable_and_bad_midi_is_rejected(self):
        image = bgm.inspect(self.source)
        track = image.track(19)
        with self.source.open('r+b') as f:
            f.seek(track.sequence.offset+48+12); f.write(struct.pack('<I', 10))
        filtered = bgm.inspect(self.source)
        self.assertEqual(len(filtered.tracks), 85)
        self.assertIsNone(filtered.track(19))
        with self.assertRaisesRegex(PatchError, 'supported MX PS2 music'):
            bgm.extract(self.source, 19, self.root/'shared.zip')
        with self.source.open('r+b') as f:
            f.seek(track.sequence.offset+36); f.write(struct.pack('<I', 0xFFFFFFF0))
        with self.assertRaisesRegex(PatchError, 'MIDI index'):
            bgm.inspect(self.source)

    def test_cancel_disk_failure_and_failed_verification_publish_nothing(self):
        audio = self.root/'tone.wav'; audio.write_bytes(b'fixture'); out = self.root/'new.iso'
        cancel = threading.Event(); cancel.set()
        with self.assertRaises(Cancelled): bgm.replace(self.source, 50, audio, out, cancel=cancel)
        with patch.object(bgm.shutil, 'disk_usage', return_value=type('Space', (), {'free': 0})()):
            with self.assertRaisesRegex(PatchError, 'space'): bgm.replace(self.source, 50, audio, out)
        with patch.object(ps2_bgm_audio, 'prepare', return_value=(bytes(64), ps2_bgm_audio.initial_ring(bytes(64), 0, 64), 0, 64, 112)), \
             patch.object(bgm, '_verify_copy', side_effect=PatchError('corrupted output')):
            with self.assertRaisesRegex(PatchError, 'corrupted output'): bgm.replace(self.source, 50, audio, out)
        self.assertFalse(out.exists()); self.assertFalse(list(self.root.glob('.retro-mx-bgm-*')))
