"""Generated fixtures only: no game executables, music or modules."""
from array import array
import hashlib
import math
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from retro_trans import game_bgm, mx_bgm, ps2_bgm_audio as audio, ps2_stream, sony_ps2_bgm, srw_z_bgm as bgm
from retro_trans.core import Cancelled, PatchError
from test_mx_bgm import both, directory_record


def fixture(path, edition='SLPS_258.87', overlap=True):
    sector = 2048
    table = list(struct.unpack('<6I', bgm.TABLE_PREFIX))
    for i in range(2, 102):
        start = (i+1)*1024*1024
        table.extend((start, start+144, start+432))
    table.append(103*1024*1024)
    elf = bytearray(4096); elf[:7] = b'\x7fELF\x01\x01\x01'
    elf[64:64+len(bgm.HEAP_ANCHOR)] = bgm.HEAP_ANCHOR
    struct.pack_into('<HH', elf, 248, 0, 306)
    struct.pack_into('<307I', elf, 256, *table)
    module = b'SYNTHETIC SOUND DRIVER'
    cnf = f'BOOT2 = cdrom0:\\{edition};1\n'.encode()
    vmap = bytearray(48); vmap[:23] = b'\\\\MODULES\\\\MODULE.BN;1\0'
    module_offset = 32*sector
    struct.pack_into('<II', vmap, 40, module_offset//sector, 1)
    archive_offset, archive_size = 40*sector, 108054672
    padding = archive_offset+mx_bgm.rounded(archive_size)
    files = {'/'+edition: (28*sector, bytes(elf)), '/SYSTEM.CNF': (30*sector, cnf),
             bgm.MODULES: (module_offset, module), '/VMAP.DAT': (33*sector, bytes(vmap)),
             bgm.ARCHIVE: (archive_offset, archive_size), '/DMY/DMY.BIN': (padding, 4*sector)}
    if overlap:
        files['/TRANSLATED.BIN'] = (padding+sector, b'generated translation sentinel')
    directories = {'': 20*sector, '/MODULES': 21*sector, '/BGM': 22*sector, '/DMY': 23*sector}
    records = {}
    with path.open('wb') as out:
        out.truncate(padding+4*sector)
        for name, (offset, data) in files.items():
            if isinstance(data, bytes):
                out.seek(offset); out.write(data)
        for parent, offset in directories.items():
            data = directory_record(b'\0', offset, sector, True)+directory_record(b'\1', 20*sector, sector, True)
            for child, child_offset in directories.items():
                if child and child.rsplit('/', 1)[0] == parent:
                    data += directory_record(child.rsplit('/', 1)[1].encode(), child_offset, sector, True)
            for name, (start, content) in files.items():
                if name.rsplit('/', 1)[0] == parent:
                    records[name] = offset+len(data)
                    data += directory_record(name.rsplit('/', 1)[1].encode()+b';1', start,
                                             content if isinstance(content, int) else len(content))
            out.seek(offset); out.write(data)
        pvd = bytearray(sector); pvd[:7] = b'\x01CD001\x01'; pvd[8:40] = b'PLAYSTATION'.ljust(32, b' ')
        pvd[80:88] = both((padding+4*sector)//sector)
        pvd[120:124] = both(1, 2); pvd[124:128] = both(1, 2); pvd[128:132] = both(sector, 2)
        pvd[132:140] = both(10); pvd[140:144] = struct.pack('<I', 18); pvd[148:152] = struct.pack('>I', 19)
        pvd[156:190] = directory_record(b'\0', 20*sector, sector, True)
        out.seek(16*sector); out.write(pvd); out.write(b'\xffCD001\x01')
        for i in range(102):
            sq, hd, bd, end = table[i*3:i*3+4]
            sequence, header = sony_ps2_bgm.bank(end-bd)
            out.seek(archive_offset+sq); out.write(sequence)
            out.seek(archive_offset+hd); out.write(header)
    return hashlib.sha256(module).hexdigest(), records


class ZTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.source = self.root/'game.iso'
        digest, self.records = fixture(self.source)
        p = patch.object(bgm, 'MODULE_SHA256', digest); p.start(); self.addCleanup(p.stop)

    def edit(self, offset, value):
        with self.source.open('r+b') as out:
            out.seek(offset); out.write(value)

    def test_dispatch_editions_and_padding_containment(self):
        image = game_bgm.inspect(self.source)
        self.assertEqual(image.edition, 'Original'); self.assertEqual(len(image.tracks), 101)
        self.assertIsNone(image.track(101)); self.assertIs(game_bgm.backend(image), bgm)
        self.assertEqual(image.module_record, self.records[bgm.MODULES])
        with self.source.open('rb') as src, self.assertRaisesRegex(PatchError, 'Overlapping'):
            mx_bgm.Iso(src)
        second = self.root/'best.iso'; fixture(second, 'SLPS_732.70')
        self.assertEqual(bgm.inspect(second).edition, 'PlayStation 2 Best')

    def test_crossing_padding_boundary_rejected(self):
        self.edit(self.records['/TRANSLATED.BIN']+10, both(5*2048))
        with self.assertRaises(PatchError): bgm.inspect(self.source)

    def test_other_games_never_enter_z_backend(self):
        for game_id, message in (('SLPS_999.99', 'not supported for this PS2 game'),):
            fixture(self.source, game_id)
            before = self.source.stat()
            with patch.object(bgm, 'inspect') as loader:
                with self.assertRaisesRegex(PatchError, message):
                    game_bgm.inspect(self.source)
                loader.assert_not_called()
            self.assertEqual(self.source.stat(), before)

    def test_dispatch_rejects_out_of_bounds_boot_and_honors_cancellation(self):
        self.edit(self.records['/SYSTEM.CNF']+10, both(4097))
        with self.assertRaisesRegex(PatchError, 'identification extent'):
            game_bgm.inspect(self.source)
        cancel = threading.Event(); cancel.set()
        with self.assertRaises(Cancelled):
            game_bgm.inspect(self.source, cancel)

    def test_overlapping_children_rejected(self):
        self.edit(self.records['/TRANSLATED.BIN']+2, both(32))
        with self.assertRaisesRegex(PatchError, 'allocation'): bgm.inspect(self.source)

    def test_unknown_driver_and_stale_selection_rejected(self):
        image = bgm.inspect(self.source)
        self.edit(image.module.offset, b'X')
        with self.assertRaisesRegex(PatchError, 'sound driver'): bgm.inspect(self.source)
        with self.assertRaises(PatchError): bgm.extract(self.source, 0, self.root/'out.zip', expected=image)

    def test_invalid_index_and_vmap_rejected(self):
        image = bgm.inspect(self.source)
        self.edit(image.table_offset+100*4, struct.pack('<I', 0))
        with self.assertRaisesRegex(PatchError, 'offsets'): bgm.inspect(self.source)
        fixture(self.source)
        self.edit(image.vmap.offset+40, struct.pack('<I', 99))
        with self.assertRaisesRegex(PatchError, 'disagree'): bgm.inspect(self.source)

    def test_extract_is_lossless_and_existing_output_preserved(self):
        image = bgm.inspect(self.source); target = self.root/'bank.zip'
        bgm.extract(self.source, 100, target, expected=image)
        with zipfile.ZipFile(target) as z, self.source.open('rb') as src:
            for name, extent in (('music.sq', image.track(100).sequence), ('music.hd', image.track(100).instruments), ('music.bd', image.track(100).samples)):
                src.seek(extent.offset); self.assertEqual(z.read(name), src.read(extent.size))
        with self.assertRaises(PatchError): bgm.extract(self.source, 100, target)

    def test_planned_append_updates_both_directory_and_game_index(self):
        image = bgm.inspect(self.source)
        with patch.object(ps2_stream, 'rebuild', return_value=(b'NEW DRIVER', 456000)) as rebuild:
            body = bytes(64); prefix = audio.initial_ring(body, 0, 64)
            changes, appended, module = bgm.build_changes(image, image.track(100), body, prefix, 0, 64, b'original')
        config = rebuild.call_args.args[1]
        row = struct.unpack_from('<8I', config, 100*32)
        self.assertEqual(row[6], image.track(100).samples.size)
        updates = dict(changes)
        self.assertEqual(updates[image.module_record+2], both(module.offset//2048))
        self.assertEqual(struct.unpack('<II', updates[image.vmap.offset+image.vmap_row+40]), (module.offset//2048, 1))
        self.assertEqual(len(appended) % 2048, 0)
        self.assertEqual(updates[image.heap_offset], struct.pack('<I', 456000))

    def test_cancel_and_disk_failure_publish_nothing(self):
        cancel = threading.Event(); cancel.set()
        with self.assertRaises(Cancelled): bgm.inspect(self.source, cancel)
        with patch('retro_trans.srw_z_bgm.shutil.disk_usage') as usage:
            usage.return_value.free = 1
            with self.assertRaisesRegex(PatchError, 'space'):
                bgm.replace(self.source, 100, self.root/'song.wav', self.root/'out.iso')
        self.assertFalse((self.root/'out.iso').exists())

    def test_copy_verification_and_corrupted_append_preserve_original(self):
        image = bgm.inspect(self.source)
        source_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()
        target = self.root/'out.iso'
        body = bytes(64); prefix = audio.initial_ring(body, 0, 64)
        with patch.object(audio, 'prepare', return_value=(body, prefix, 0, 64, 112)), \
                patch.object(ps2_stream, 'rebuild', return_value=(b'NEW DRIVER', 456000)):
            result = bgm.replace(self.source, 0, self.root/'input.wav', target, expected=image)
            self.assertEqual(result['source_sha256'], source_hash)
            self.assertEqual(result['output_sha256'], hashlib.sha256(target.read_bytes()).hexdigest())
            with self.assertRaises(PatchError):
                bgm.replace(self.source, 0, self.root/'input.wav', target)
            original_verify = bgm._verify_copy
            def corrupt(source, temporary, *args):
                with temporary.open('r+b') as f:
                    f.seek(-1, 2); f.write(b'X')
                return original_verify(source, temporary, *args)
            failed = self.root/'corrupted.iso'
            with patch.object(bgm, '_verify_copy', side_effect=corrupt), self.assertRaisesRegex(PatchError, 'appended'):
                bgm.replace(self.source, 0, self.root/'input.wav', failed)
            self.assertFalse(failed.exists())
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(), source_hash)
        self.assertFalse(list(self.root.glob('.retro-z-bgm-*')))


class AudioTests(unittest.TestCase):
    def test_encoder_roundtrip_and_loop_reset(self):
        pcm = array('h', (round(12000*math.sin(2*math.pi*733*i/44100)) for i in range(2800)))
        encoded = audio.encode(pcm, reset_blocks=(50,))
        decoded = []; h1 = h2 = 0
        for p in range(0, len(encoded), 16):
            header = encoded[p]; a, b = audio.COEFFICIENTS[header >> 4]
            for index in range(28):
                value = (encoded[p+2+index//2] >> (4*(index % 2))) & 15
                if value >= 8: value -= 16
                sample = max(-32768, min(32767, (value << 12 >> (header & 15))+((h1*a+h2*b+32) >> 6)))
                decoded.append(sample); h2, h1 = h1, sample
        error = math.sqrt(sum((a-b)**2 for a, b in zip(pcm, decoded))/len(pcm))
        self.assertLess(error, 300)
        self.assertEqual(encoded[0] >> 4, 0); self.assertEqual(encoded[50*16] >> 4, 0)

    def test_short_long_and_nonlooping_prefix(self):
        body = bytes(range(64))
        prefix = audio.initial_ring(body, 16, 64)
        self.assertEqual(len(prefix), ps2_stream.RING)
        self.assertEqual(prefix[1], 6); self.assertEqual(prefix[-15], 3)
        self.assertEqual(prefix[64:65], body[16:17])
        silence = audio.initial_ring(body, 64, 64)
        self.assertFalse(any(silence[66:80]))
        long = audio.initial_ring(bytes(ps2_stream.RING+32), 0, ps2_stream.RING+32)
        self.assertEqual(len(long), ps2_stream.RING)

    def test_compression_strict_roundtrip_and_truncation(self):
        for size in (96, 256, 16384, 450000):
            data = bytes(i % 251 for i in range(size)); packed = ps2_stream.pack(data)
            self.assertEqual(ps2_stream.unpack(packed), data)
            with self.assertRaises(PatchError): ps2_stream.unpack(packed[:-1])
        with self.assertRaises(PatchError): ps2_stream.unpack(b'\x00'*20)

    def test_generated_bank_and_adapter_have_no_game_dependencies(self):
        sq, hd = sony_ps2_bgm.bank(ps2_stream.RING)
        self.assertEqual(struct.unpack_from('<I', sq, 28)[0], len(sq))
        self.assertEqual(struct.unpack_from('<II', hd, 28), (len(hd), ps2_stream.RING))
        adapter = ps2_stream.adapter()
        self.assertGreater(adapter['symbols']['config'], 0x3000)
        source = Path(__file__).resolve().parents[1]/'native/srw_z_bgm/stream.c'
        self.assertEqual(adapter['source_sha256'], hashlib.sha256(source.read_bytes().replace(b'\r\n', b'\n')).hexdigest())

    def test_sequence_commits_native_loop_markers(self):
        # EZMIDI ignores bare NRPN selectors. Regression for a real native
        # playback failure: a held note fell silent at the first loop end.
        sq, _ = sony_ps2_bgm.bank(ps2_stream.RING)
        midi = struct.unpack_from('<I', sq, 36)[0]
        record = midi + struct.unpack_from('<I', sq, midi+16)[0]
        p = record + struct.unpack_from('<I', sq, record)[0]
        status = None; selector = {}; commits = []; tick = 0; notes = []
        while True:
            delta = 0
            while True:
                b = sq[p]; p += 1; delta = (delta << 7) | (b & 127)
                if b < 128: break
            tick += delta
            if sq[p] >= 128: status = sq[p]; p += 1
            if status == 255:
                kind = sq[p]; p += 1
                if kind == 47: break
                self.assertEqual(kind, 81)
                size = sq[p]; p += size+1
            elif status & 240 == 192:
                p += 1
            elif status & 240 == 144:
                notes.append(tick); p += 2
            else:
                self.assertEqual(status & 240, 176)
                control, value = sq[p:p+2]; p += 2
                if control == 99: selector[status & 15] = value
                if control == 6:
                    commits.append((selector.get(status & 15), value, tick))
        self.assertEqual(notes, [0])
        self.assertEqual([(kind, number) for kind, number, _ in commits], [(0, 0), (1, 0)])
        self.assertGreater(commits[1][2], commits[0][2])


if __name__ == '__main__':
    unittest.main()
