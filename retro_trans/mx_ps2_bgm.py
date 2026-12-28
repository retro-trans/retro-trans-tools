"""Version-checked MX PS2 music streaming, always written to a new ISO."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import shutil
import struct
import tempfile
import zipfile

from .core import check_cancel, output_path, publish_output, report
from .mx_bgm import Extent, Iso, require, rounded, stamp, _verify_copy
from . import mx_ps2_stream, ps2_bgm_audio, sony_ps2_bgm

ARCHIVE = '/DATA/SND.BIN'
TABLE = '/DATA/SNDH.BIN'
MODULE = '/IRX/NGYSND.IRX'
DEPENDENCIES = {
    MODULE: mx_ps2_stream.DRIVER_SHA256,
    '/IRX/NGYHSYN.IRX': 'efbba1fb32e8d82a38402b1a4abb114feb1441b12b6593c1954fc18318436e5f',
    '/IRX/NGYCDVD.IRX': 'f8575c7e9659b7a9240e5002773eea58c87acac3ca9faee61276ed4d52351eb8',
    '/IRX/MODHSYN.IRX': '2f93a4794d46df11a18d39563fb28e9fb523a9804964edb6f4241aa5c52bbe24',
    '/IRX/MODMIDI.IRX': 'c9d4378cc1c067382b416faf560dbfa51583879649479535846c7e10a50969a1',
    '/IRX/LIBSD.IRX': '767f44ab4fc4d58d7a49ec10a53015324ddd6ce898c108fbe1654b51553f0e58',
}
GUIDE = ('SRW MX (PS2), SLPS-25345, Japanese or compatible English ISO. '
         'Choose Load tracks, then a numbered music bank to extract or replace. '
         'Movie/streamed music and banks containing multiple cues are not listed. '
         'Original sequence and instrument banks extract as a ZIP, not a rendered song.\n\n'
         'Music converts offline to 44,100 Hz mono PS2 ADPCM, up to 30 minutes. '
         'The playback adapter streams full-length songs from appended disc data. '
         'Whole track, No loop and Custom seconds are supported; Keep file loop means no loop for PS2. '
         'This implementation accepts one replacement per clean ISO.\n\n'
         'Custom-music ISOs cannot receive normal translation updates. Keep a clean ISO, '
         'update that clean copy, then reapply music. The source stays unchanged. '
         'PS2 playback support is experimental; physical-hardware testing is pending.')


@dataclass(frozen=True)
class Track:
    id: int
    sequence: Extent
    instruments: Extent
    samples: Extent
    row_offset: int

    @property
    def label(self):
        return 'Track {}'.format(self.id)


@dataclass(frozen=True)
class Image:
    path: Path
    identity: tuple
    edition: str
    archive: Extent
    table: Extent
    module: Extent
    module_record: int
    tracks: tuple

    def track(self, track_id):
        return next((t for t in self.tracks if t.id == track_id), None)


def inspect(path, cancel=None, progress=None):
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink(), 'Choose a plain local MX PS2 ISO.')
    identity = stamp(path.stat())
    report(progress, 'Reading MX PS2 music banks', None)
    with path.open('rb') as src:
        require(stamp(os.fstat(src.fileno())) == identity, 'The source ISO changed. Load tracks again.')
        iso = Iso(src, cancel)
        import re
        require(re.search(rb'(?im)^BOOT2\s*=\s*cdrom0:\\SLPS_253\.45;1\s*$', iso.file('/SYSTEM.CNF', 4096)),
                'Choose SRW MX for PS2 (SLPS-25345).')
        for name, digest in DEPENDENCIES.items():
            require(hashlib.sha256(iso.file(name, 1024*1024)).hexdigest() == digest,
                    'Unsupported or already customized MX PS2 sound driver. Start from a clean Japanese or English ISO.')
        require(ARCHIVE in iso.files and TABLE in iso.files, 'MX PS2 music archive is missing.')
        archive, table = iso.files[ARCHIVE], iso.files[TABLE]
        for name in (ARCHIVE, TABLE, MODULE):
            e = iso.files[name]
            require(iso.extents.count((e.offset, e.offset+rounded(e.size))) == 1,
                    'An editable MX PS2 file shares an ISO allocation.')
        header = iso.file(TABLE, 1024*1024)
        require(len(header) >= 48+86*32 and struct.unpack_from('<3I', header) == (48, 86, 2800),
                'Unsupported MX PS2 music index.')
        tracks, allocations = [], []
        for number in range(86):
            row = struct.unpack_from('<8I', header, 48+number*32)
            extents = [Extent(archive.offset+row[k]*2048, row[k+3]) for k in range(3)]
            for e in extents:
                require(0 < e.size <= 2*1024*1024 and archive.offset <= e.offset
                        and e.offset+rounded(e.size) <= archive.offset+archive.size,
                        'Invalid MX PS2 music-bank allocation.')
                allocations.append((e.offset, e.offset+rounded(e.size)))
            sq, hd, bd = extents
            sequence, bank = iso.read(sq.offset, min(sq.size, 48)), iso.read(hd.offset, min(hd.size, 80))
            require(len(sequence) == 48 and sequence[:16] == b'IECSsreV\x10\0\0\0\0\0\x02\0'
                    and sequence[16:24] == b'IECSuqeS' and struct.unpack_from('<I', sequence, 28)[0] == sq.size,
                    'Unsupported MX PS2 music sequence: '+str(number))
            require(len(bank) == 80 and bank[:16] == sequence[:16] and bank[16:24] == b'IECSdaeH'
                    and struct.unpack_from('<II', bank, 28) == (hd.size, bd.size),
                    'Unsupported MX PS2 instrument bank: '+str(number))
            # Some entries are shared multi-cue banks, not individual songs.
            # Replacing them with one sequence would break other cue indices.
            midi_offset = struct.unpack_from('<I', sequence, 36)[0]
            require(48 <= midi_offset <= sq.size-20, 'Invalid MX PS2 MIDI index.')
            midi = iso.read(sq.offset+midi_offset, 16)
            require(midi[:8] == b'IECSidiM', 'Invalid MX PS2 MIDI chunk.')
            if struct.unpack_from('<I', midi, 12)[0] == 0:
                tracks.append(Track(number, sq, hd, bd, table.offset+48+number*32))
        previous = archive.offset
        for start, end in sorted(allocations):
            require(start >= previous, 'MX PS2 music banks overlap; individual replacement is unsafe.')
            previous = end
        # All music precedes the next sound category. Never overwrite SFX/voices.
        next_row = struct.unpack_from('<8I', header, 2800)
        require(previous <= archive.offset+min(next_row[:3])*2048, 'MX music overlaps other sound data.')
        require(tracks, 'No supported individual MX PS2 music banks were found.')
        require(stamp(os.fstat(src.fileno())) == identity and stamp(path.stat()) == identity,
                'The source ISO changed. Load tracks again.')
    return Image(path, identity, 'SLPS-25345', archive, table, iso.files[MODULE], iso.records[MODULE], tuple(tracks))


def selected(source, track_id, expected, cancel, progress):
    image = inspect(source, cancel, progress)
    require(expected is None or image == expected, 'The source ISO changed. Load tracks again.')
    track = image.track(track_id)
    require(track is not None, 'Choose a supported MX PS2 music track.')
    return image, track


def extract(source, track_id, output, *, expected=None, cancel=None, progress=None):
    output = output_path(output, (source,))
    image, track = selected(source, track_id, expected, cancel, progress)
    require(shutil.disk_usage(output.parent).free >= track.samples.size+2*1024*1024, 'Not enough free space.')
    with tempfile.TemporaryDirectory(prefix='.retro-mx-bgm-', dir=output.parent) as folder:
        temporary, hashes = Path(folder)/'bank.zip', {}
        with image.path.open('rb') as src, zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as z:
            for name, extent in (('music.sq', track.sequence), ('music.hd', track.instruments), ('music.bd', track.samples)):
                check_cancel(cancel); src.seek(extent.offset); data = src.read(extent.size)
                require(len(data) == extent.size, 'The source music bank is truncated.')
                hashes[name] = hashlib.sha256(data).hexdigest(); z.writestr(name, data)
        with zipfile.ZipFile(temporary) as z:
            require(all(hashlib.sha256(z.read(n)).hexdigest() == h for n, h in hashes.items()), 'Music extraction verification failed.')
        require(stamp(image.path.stat()) == image.identity, 'The source ISO changed during extraction.')
        check_cancel(cancel); publish_output(temporary, output)
    return output


def build_changes(image, track, body, prefix, first, end, original):
    base = image.identity[2]
    require(base % 2048 == 0, 'The ISO is not sector-aligned.')
    config = bytearray(86*32)
    struct.pack_into('<8I', config, track.id*32, track.samples.offset//2048,
                     base//2048, (base+len(prefix))//2048, len(body), first, end, 0, 1)
    module = mx_ps2_stream.install(original, config)
    appended = prefix+body+bytes(rounded(len(body))-len(body))
    module_lba = (base+len(appended))//2048
    appended += module+bytes(rounded(len(module))-len(module))
    require(base+len(appended) <= 8*1024**3, 'The custom ISO exceeds the supported PS2 disc size.')
    sq, hd = sony_ps2_bgm.bank(mx_ps2_stream.RING, loop_channel=0)
    require(len(sq) <= track.sequence.size and len(hd) <= track.instruments.size,
            'This MX PS2 track cannot hold the streaming metadata.')
    both = lambda value: struct.pack('<I', value)+struct.pack('>I', value)
    changes = ((track.sequence.offset, sq+bytes(track.sequence.size-len(sq))),
               (track.instruments.offset, hd+bytes(track.instruments.size-len(hd))),
               (track.row_offset+12, struct.pack('<3I', len(sq), len(hd), mx_ps2_stream.RING)),
               (image.module_record+2, both(module_lba)),
               (image.module_record+10, both(len(module))),
               (16*2048+80, both((base+len(appended))//2048)))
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
    with tempfile.TemporaryDirectory(prefix='.retro-mx-bgm-', dir=output.parent) as folder:
        body, prefix, first, end, samples = ps2_bgm_audio.prepare(replacement, Path(folder), loop,
                                                loop_start, loop_end, cancel, progress)
        with image.path.open('rb') as src:
            src.seek(image.module.offset); original_module = src.read(image.module.size)
        changes, appended, module = build_changes(image, track, body, prefix, first, end, original_module)
        require(shutil.disk_usage(output.parent).free >= size+len(appended)+64*1024*1024, 'Not enough free space to save the custom ISO.')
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
            result = Iso(src, cancel)
            require(result.files[MODULE] == module and result.files[ARCHIVE] == image.archive
                    and result.files[TABLE] == image.table, 'The output ISO failed extent verification.')
        require(stamp(image.path.stat()) == image.identity, 'The source ISO changed before completion.')
        check_cancel(cancel); publish_output(temporary, output)
    report(progress, 'MX PS2 custom music ISO verified', 1)
    return dict(output=output, source_sha256=original.hexdigest(), output_sha256=digest,
                track_id=track_id, audio_bytes=len(body), audio_sha256=hashlib.sha256(body).hexdigest(),
                audio_samples=samples, rate=44100, channels=1)
