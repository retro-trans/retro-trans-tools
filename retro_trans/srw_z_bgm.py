"""Version-checked, copy-only SRW Z PS2 sampled-music insertion."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import struct
import shutil
import tempfile
import zipfile

from .core import check_cancel, output_path, publish_output, report, sha256_file
from .mx_bgm import Extent, Iso, require, rounded, stamp, _verify_copy
from . import ps2_bgm_audio, ps2_stream, sony_ps2_bgm

ARCHIVE = '/BGM/BGM.BIN'
MODULES = '/MODULES/MODULE.BN'
MODULE_SHA256 = 'cc8a6a14eb0cd23cf309ee085dc6fa8139df3c5997789467a4c8974333b64e44'
IDS = {'SLPS_258.87': 'Original', 'SLPS_732.70': 'PlayStation 2 Best'}
TABLE_PREFIX = struct.pack('<6I', 0, 31088, 41456, 997968, 1023952, 1035584)
COUNT = 102
HEAP_ANCHOR = bytes.fromhex('46608070465a0000a027060000000000ffffffff0000000003000000')
GUIDE = ('SRW Z (PS2), Original SLPS-25887 or PlayStation 2 Best SLPS-73270. '
         'Choose a clean Japanese or English ISO, Load tracks, and select music. '
         'Tracks 0–99 are music banks; Track 100 is a short cue that the game may stop early.\n\n'
         'Replacement songs convert offline to 44,100 Hz mono PS2 ADPCM, up to 30 minutes. '
         'A streaming playback adapter removes the original instrument-bank duration limit. '
         'Whole track, No loop and Custom seconds are supported. Keep file loop means no loop for PS2. '
         'Extract saves the original sequence/instrument/sample bank as a ZIP, not a rendered song.\n\n'
         'This first implementation accepts one replacement per clean ISO. '
         'Start from your clean ISO to choose a different song. Customized ISOs cannot receive normal '
         'translation updates; update a clean copy, then reapply your music. '
         'PS2 playback support is experimental; physical-hardware validation is pending.')


@dataclass(frozen=True)
class Track:
    id: int
    sequence: Extent
    instruments: Extent
    samples: Extent

    @property
    def label(self):
        return 'Track {}{}'.format(self.id, ' (short cue)' if self.id == 100 else '')


@dataclass(frozen=True)
class Image:
    path: Path
    identity: tuple
    edition: str
    archive: Extent
    executable: Extent
    table_offset: int
    tracks: tuple
    driver_sha256: str
    module: Extent
    module_record: int
    vmap: Extent
    vmap_row: int
    heap_offset: int

    def track(self, track_id):
        return next((track for track in self.tracks if track.id == track_id), None)


def inspect(path, cancel=None, progress=None):
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink(), 'Choose a plain local SRW Z ISO.')
    identity = stamp(path.stat())
    report(progress, 'Reading SRW Z music banks', None)
    with path.open('rb') as stream:
        require(stamp(os.fstat(stream.fileno())) == identity, 'The input ISO changed. Load tracks again.')
        iso = Iso(stream, cancel, overlap_containers=('/DMY/DMY.BIN',))
        cnf = iso.file('/SYSTEM.CNF', 4096)
        boot = re.search(rb'(?im)^BOOT2\s*=\s*cdrom0:\\(SLPS_\d{3}\.\d{2});1\s*$', cnf)
        require(boot is not None and boot[1].decode() in IDS,
                'Choose SRW Z (SLPS-25887 or SLPS-73270), not Z Special Disc or Z3.')
        executable = '/' + boot[1].decode()
        elf = iso.file(executable, 8*1024*1024)
        require(elf[:7] == b'\x7fELF\x01\x01\x01', 'Unsupported SRW Z executable.')
        table = elf.find(TABLE_PREFIX)
        require(table >= 8 and elf.find(TABLE_PREFIX, table+1) == -1
                and struct.unpack_from('<HH', elf, table-8) == (0, COUNT*3)
                and table+(COUNT*3+1)*4 <= len(elf), 'Unsupported SRW Z music index.')
        require(ARCHIVE in iso.files, 'SRW Z music archive is missing.')
        archive = iso.files[ARCHIVE]
        require(108054672 <= archive.size <= 256*1024*1024, 'Unsupported SRW Z music archive size.')
        # Never edit an alias or a music archive inside translation padding.
        for name in (ARCHIVE, MODULES, executable, '/VMAP.DAT'):
            require(name in iso.files, 'A required SRW Z file is missing: '+name)
            e = iso.files[name]
            require(iso.extents.count((e.offset, e.offset+rounded(e.size))) == 1,
                    'An editable SRW Z file shares an ISO allocation.')
            dummy = iso.files['/DMY/DMY.BIN']
            require(e.offset+rounded(e.size) <= dummy.offset or e.offset >= dummy.offset+rounded(dummy.size),
                    'An editable SRW Z file overlaps disc padding.')
        offsets = struct.unpack_from('<'+'I'*(COUNT*3+1), elf, table)
        require(offsets[0] == 0 and offsets[-1] <= archive.size
                and all(a < b and a % 16 == 0 for a, b in zip(offsets, offsets[1:])),
                'Invalid or overlapping SRW Z music-bank offsets.')
        tracks = []
        for number in range(COUNT):
            sq, hd, bd, end = offsets[number*3:number*3+4]
            sequence = iso.read(archive.offset+sq, min(48, hd-sq))
            header = iso.read(archive.offset+hd, min(80, bd-hd))
            require(len(sequence) == 48 and sequence[:16] == b'IECSsreV\x10\0\0\0\0\0\x02\0'
                    and sequence[16:24] == b'IECSuqeS'
                    and 48 <= struct.unpack_from('<I', sequence, 28)[0] <= hd-sq,
                    'Invalid SRW Z music sequence: '+str(number))
            require(len(header) == 80 and header[:16] == sequence[:16]
                    and header[16:24] == b'IECSdaeH'
                    and 80 <= struct.unpack_from('<I', header, 28)[0] <= bd-hd
                    and 0 < struct.unpack_from('<I', header, 32)[0] <= end-bd,
                    'Invalid SRW Z instrument bank: '+str(number))
            if number != 101:  # Native silent/dummy entry, never offered as music.
                tracks.append(Track(number, Extent(archive.offset+sq, hd-sq),
                    Extent(archive.offset+hd, bd-hd), Extent(archive.offset+bd, end-bd)))
        driver = hashlib.sha256(iso.file(MODULES, 2*1024*1024)).hexdigest()
        require(driver == MODULE_SHA256,
                'This SRW Z sound driver is unsupported or already customized. Start from a clean Japanese or English ISO.')
        heap = elf.find(HEAP_ANCHOR)
        require(heap >= 0 and elf.find(HEAP_ANCHOR, heap+1) == -1,
                'Unsupported SRW Z sound-module allocation.')
        vmap = iso.file('/VMAP.DAT', 64*1024)
        rows = [p for p in range(0, len(vmap)-47, 48)
                if b'/'.join(x for x in vmap[p:p+40].split(b'\0')[0].replace(b'\\', b'/').split(b'/') if x)
                == b'MODULES/MODULE.BN;1']
        require(len(rows) == 1 and struct.unpack_from('<II', vmap, rows[0]+40)
                == (iso.files[MODULES].offset//2048, rounded(iso.files[MODULES].size)//2048),
                'SRW Z module directory and loading index disagree.')
        require(stamp(os.fstat(stream.fileno())) == identity and stamp(path.stat()) == identity,
                'The input ISO changed. Load tracks again.')
    report(progress, 'Found {} SRW Z music tracks'.format(len(tracks)), 1)
    return Image(path, identity, IDS[boot[1].decode()], archive, iso.files[executable],
                 iso.files[executable].offset+table, tuple(tracks), driver, iso.files[MODULES],
                 iso.records[MODULES], iso.files['/VMAP.DAT'], rows[0], iso.files[executable].offset+heap+8)


def selected(source, track_id, expected, cancel, progress):
    image = inspect(source, cancel, progress)
    require(expected is None or image == expected, 'The input ISO changed. Load tracks again.')
    track = image.track(track_id)
    require(track is not None, 'Choose a supported SRW Z track.')
    return image, track


def extract(source, track_id, output, *, expected=None, cancel=None, progress=None):
    output = output_path(output, (source,))
    image, track = selected(source, track_id, expected, cancel, progress)
    require(shutil.disk_usage(output.parent).free >= track.samples.size+2*1024*1024,
            'Not enough space to extract the music bank.')
    with tempfile.TemporaryDirectory(prefix='.retro-z-bgm-', dir=output.parent) as folder:
        temporary = Path(folder)/'bank.zip'
        hashes = {}
        with image.path.open('rb') as src, zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as z:
            for name, extent in (('music.sq', track.sequence), ('music.hd', track.instruments), ('music.bd', track.samples)):
                check_cancel(cancel); src.seek(extent.offset); data = src.read(extent.size)
                require(len(data) == extent.size, 'The source music bank is truncated.')
                hashes[name] = hashlib.sha256(data).hexdigest(); z.writestr(name, data)
        with zipfile.ZipFile(temporary) as z:
            require(all(hashlib.sha256(z.read(name)).hexdigest() == digest for name, digest in hashes.items()),
                    'Extracted music-bank verification failed.')
        require(stamp(image.path.stat()) == image.identity, 'The source ISO changed during extraction.')
        check_cancel(cancel); publish_output(temporary, output)
    report(progress, 'Original sequence and instrument bank extracted', 1)
    return output


def build_changes(image, track, body, prefix, first, end, packed):
    """Plan all edits before copying. The original archive allocation stays put."""
    base = image.identity[2]
    initial_lba, audio_lba = base//2048, (base+len(prefix))//2048
    config = bytearray(102*32)
    # Only the short cue uses the preloaded-memory transfer path. Matching its
    # exact original BD length plus native BGM address avoids intercepting SFX.
    preload = track.samples.size if track.id == 100 else 0
    struct.pack_into('<8I', config, track.id*32, track.samples.offset-image.archive.offset,
                     initial_lba, audio_lba, len(body), first, end, preload, 1)
    module, allocation = ps2_stream.rebuild(packed, config)
    appended = prefix+body+bytes(rounded(len(body))-len(body))
    module_lba = (base+len(appended))//2048
    appended += module+bytes(rounded(len(module))-len(module))
    total = base+len(appended)
    require(total < 0x100000000, 'The custom ISO would exceed the supported 4 GiB image limit.')
    sq, hd = sony_ps2_bgm.bank(ps2_stream.RING)
    require(len(sq) <= track.sequence.size and len(hd) <= track.instruments.size,
            'This music entry cannot hold the streaming metadata.')
    both = lambda value: struct.pack('<I', value)+struct.pack('>I', value)
    changes = ((track.sequence.offset, sq+bytes(track.sequence.size-len(sq))),
               (track.instruments.offset, hd+bytes(track.instruments.size-len(hd))),
               (image.module_record+2, both(module_lba)),
               (image.module_record+10, both(len(module))),
               (16*2048+80, both(total//2048)),
               (image.vmap.offset+image.vmap_row+40, struct.pack('<II', module_lba, rounded(len(module))//2048)),
               (image.heap_offset, struct.pack('<I', allocation)))
    previous = 0
    for offset, data in sorted(changes):
        require(previous <= offset <= base-len(data), 'Overlapping or out-of-bounds music edit.')
        previous = offset+len(data)
    return changes, appended, Extent(module_lba*2048, len(module))


def replace(source, track_id, replacement, output, *, expected=None, loop='whole', loop_start=None,
            loop_end=None, cancel=None, progress=None):
    output = output_path(output, (source, replacement))
    image, track = selected(source, track_id, expected, cancel, progress)
    size = image.identity[2]
    require(shutil.disk_usage(output.parent).free >= size+400*1024*1024,
            'Not enough free space for the new ISO and temporary audio conversion.')
    with tempfile.TemporaryDirectory(prefix='.retro-z-bgm-', dir=output.parent) as folder:
        body, prefix, first, end, samples = ps2_bgm_audio.prepare(replacement, Path(folder), loop,
                                                loop_start, loop_end, cancel, progress)
        with image.path.open('rb') as src:
            src.seek(image.module.offset); packed = src.read(image.module.size)
        require(hashlib.sha256(packed).hexdigest() == MODULE_SHA256, 'The source sound driver changed.')
        changes, appended, module = build_changes(image, track, body, prefix, first, end, packed)
        require(shutil.disk_usage(output.parent).free >= size+len(appended)+64*1024*1024,
                'Not enough free space to save the custom ISO.')
        temporary, original = Path(folder)/'disc.part', hashlib.sha256()
        with image.path.open('rb') as src, temporary.open('wb') as dst:
            require(stamp(os.fstat(src.fileno())) == image.identity, 'The source ISO changed.')
            copied = 0
            while copied < size:
                check_cancel(cancel); block = src.read(min(1024*1024, size-copied))
                require(block, 'The source ISO was truncated.')
                dst.write(block); original.update(block); copied += len(block)
                report(progress, 'Copying the original ISO', .4*copied/size)
            for offset in range(0, len(appended), 1024*1024):
                check_cancel(cancel); dst.write(appended[offset:offset+1024*1024])
            require(stamp(os.fstat(src.fileno())) == image.identity, 'The source ISO changed while copying.')
        with temporary.open('r+b') as dst:
            for offset, data in changes:
                check_cancel(cancel); dst.seek(offset); dst.write(data)
            dst.flush(); os.fsync(dst.fileno())
        digest = _verify_copy(image.path, temporary, size, changes, original.hexdigest(), cancel, progress, appended)
        with temporary.open('rb') as src:
            result = Iso(src, cancel, overlap_containers=('/DMY/DMY.BIN',))
            require(result.files[MODULES] == module and result.files[ARCHIVE] == image.archive,
                    'The output ISO failed extent verification.')
        require(stamp(image.path.stat()) == image.identity, 'The source ISO changed before completion.')
        check_cancel(cancel); publish_output(temporary, output)
    report(progress, 'SRW Z custom music ISO verified', 1)
    return dict(output=output, source_sha256=original.hexdigest(), output_sha256=digest,
                track_id=track_id, audio_bytes=len(body), audio_sha256=hashlib.sha256(body).hexdigest(),
                audio_samples=samples, rate=44100, channels=1)
