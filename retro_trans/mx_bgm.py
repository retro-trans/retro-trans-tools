"""MX Portable BGM: bounded ISO9660 reads and verified, in-slot audio edits.

No game data, title strings or music is distributed with this module.
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import shutil
import struct
import tempfile

from .core import PatchError, check_cancel, output_path, publish_output, report, sha256_file
from .z3_saves import sfo_text

SECTOR = 2048
TABLE = 0x221180
ROWS = TABLE + 32
ROW_COUNT = 86
DATABASE = '/PSP_GAME/USRDIR/STATIC2_ADD.BIN'
ARCHIVE = '/PSP_GAME/USRDIR/SNDSTRM.BIN'
UPDATE_WARNING = ('This custom-music ISO cannot receive normal translation updates. '
                  'Keep a clean ISO, apply future updates to that clean copy, then reapply your music. '
                  'Your source ISO will stay unchanged.')
GUIDE = ('Select a Japanese or English MX Portable ISO (ULJS-00041), then Load tracks. '
         'Track 81 is the title screen. Extract saves the original ATRAC3 RIFF (.at3).\n\n'
         'Choose WAV, MP3, FLAC, M4A/AAC, OGG/Opus, AIFF, WMA or audio from MP4/MKV/WebM/AVI. '
         'The bundled tools convert it offline to matching stereo ATRAC3. Video uses its first audio track. '
         'Compatible ATRAC3 RIFF (.at3/.wav) files can also be used directly. '
         'Larger replacements are refused; use shorter audio.\n\n'
         'Choose a loop setting and a new ISO filename. Whole track is the default. '
         'File loop preserves loops in prepared ATRAC3 only; other formats use no loop with that setting.\n\n'
         'Only the selected audio slot and its length field change. Translation, artwork, '
         'other music and voices are preserved. '+UPDATE_WARNING+'\n\n'
         'Custom loop times are seconds in the decoded music, with an exclusive end time. '
         'Emulator title-screen playback is tested; battle playback and physical PSP testing remain pending.')


def require(condition, message):
    if not condition:
        raise PatchError(message)


def rounded(size):
    return (size + SECTOR - 1) // SECTOR * SECTOR


def stamp(stat):
    # Windows stat/fstat disagree on ctime (creation vs metadata-change time).
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


@dataclass(frozen=True)
class Extent:
    offset: int
    size: int


class Iso:
    """Strict single-volume, contiguous ISO9660 reader for plain PSP images."""
    def __init__(self, stream, cancel=None, *, overlap_containers=()):
        self.stream, self.cancel = stream, cancel
        self.size = os.fstat(stream.fileno()).st_size
        self.limit = self.size
        pvd = self.read(16 * SECTOR, SECTOR)
        require(pvd[:7] == b'\x01CD001\x01', 'Choose a plain ISO; compressed images are not supported here.')
        require(self.both(pvd, 128, 2) == SECTOR and self.both(pvd, 120, 2) == 1
                and self.both(pvd, 124, 2) == 1, 'Unsupported ISO sector size or volume set.')
        self.limit = self.both(pvd, 80, 4) * SECTOR
        require(17 * SECTOR <= self.limit <= self.size and self.size % SECTOR == 0, 'Invalid ISO volume extent.')
        require(self.read(17*SECTOR, 7) == b'\xffCD001\x01', 'Unsupported ISO volume descriptors.')
        self.files, self.extents, self.directories = {}, [(0, 18*SECTOR)], set()
        self.records = {}
        path_size = self.both(pvd, 132, 4)
        require(0 < path_size <= 1024*1024, 'Invalid ISO path-table size.')
        locations = {int.from_bytes(pvd[p:p+4], order) for p, order in
                     ((140, 'little'), (144, 'little'), (148, 'big'), (152, 'big'))} - {0}
        require(locations, 'Missing ISO path tables.')
        for lba in locations:
            require(lba*SECTOR+rounded(path_size) <= self.limit, 'Invalid ISO path-table allocation.')
            self.extents.append((lba*SECTOR, lba*SECTOR+rounded(path_size)))
        self.walk(pvd[156:156+pvd[156]], '', 0, 16*SECTOR+156)
        # Translated BOOT/EBOOT may share an unchanged allocation. Partial
        # overlaps are invalid; the two editable files must never have aliases.
        allocations = set(self.extents)
        # Some translated PS2 discs put files inside a named padding file.
        # Only an explicit game profile may allow that container, and its
        # children still must be disjoint and fully contained.
        for name in overlap_containers:
            require(name in self.files, 'The expected ISO padding container is missing.')
            e = self.files[name]
            container = (e.offset, e.offset+rounded(e.size))
            for a, b in allocations:
                require(b <= container[0] or a >= container[1]
                        or container[0] <= a <= b <= container[1],
                        'An ISO file crosses the padding-container boundary.')
            allocations.discard(container)
        previous = 0
        for start, end in sorted(allocations):
            require(start >= previous, 'Overlapping ISO files or directories are unsupported.')
            previous = end
        for name in (ARCHIVE, DATABASE):
            if name in self.files:
                e = self.files[name]
                require(self.extents.count((e.offset, e.offset+rounded(e.size))) == 1,
                        'The MX audio archive/database shares an ISO allocation with another file.')

    def read(self, offset, size):
        check_cancel(self.cancel)
        require(0 <= offset <= self.limit and 0 <= size <= self.limit-offset, 'An ISO extent is out of bounds.')
        self.stream.seek(offset)
        result = self.stream.read(size)
        require(len(result) == size, 'The ISO is truncated.')
        return result

    @staticmethod
    def both(data, offset, width):
        a, b = data[offset:offset+width], data[offset+width:offset+2*width]
        require(len(a) == width and len(b) == width and int.from_bytes(a, 'little') == int.from_bytes(b, 'big'),
                'The ISO contains inconsistent extent metadata.')
        return int.from_bytes(a, 'little')

    def record(self, data):
        require(len(data) >= 34 and data[0] == len(data) and 33+data[32] <= len(data), 'Invalid ISO directory record.')
        require(data[1] == 0 and data[26:28] == b'\0\0' and not data[25] & (0x80 | 4)
                and self.both(data, 28, 2) == 1, 'Extended, interleaved or multi-extent ISO files are unsupported.')
        offset, size = self.both(data, 2, 4)*SECTOR, self.both(data, 10, 4)
        require(offset >= 18*SECTOR and offset + rounded(size) <= self.limit, 'Invalid ISO file allocation.')
        return Extent(offset, size)

    def walk(self, record, path, depth, record_offset=None):
        require(depth <= 12 and len(self.files)+len(self.directories) < 20000, 'The ISO directory tree is too large.')
        extent = self.record(record)
        if extent.size:
            self.extents.append((extent.offset, extent.offset+rounded(extent.size)))
        if not record[25] & 2:
            require(path not in self.files, 'Duplicate ISO file path.')
            self.files[path] = extent
            self.records[path] = record_offset
            return
        require(extent.offset not in self.directories and 0 < extent.size <= 8*1024*1024, 'Invalid or repeated ISO directory.')
        self.directories.add(extent.offset)
        data, pos, names = self.read(extent.offset, extent.size), 0, set()
        while pos < len(data):
            n = data[pos]
            if not n:
                end = min(rounded(pos+1), len(data))
                require(not any(data[pos:end]), 'Invalid ISO directory padding.')
                pos = end
                continue
            require(n >= 34 and pos+n <= len(data) and pos % SECTOR+n <= SECTOR, 'Truncated ISO directory entry.')
            row = data[pos:pos+n]
            pos += n
            self.record(row)
            name = row[33:33+row[32]].split(b';', 1)[0]
            if name in (b'\0', b'\1'):
                continue
            require(name and name not in names and all(32 < c < 127 and c not in (47, 92) for c in name),
                    'Invalid or ambiguous ISO filename.')
            names.add(name)
            self.walk(row, path+'/'+name.decode('ascii'), depth+1, extent.offset+pos-n)

    def file(self, name, maximum):
        require(name in self.files, 'Required game file is missing: '+name)
        extent = self.files[name]
        require(0 < extent.size <= maximum, 'Unsupported game file size: '+name)
        return self.read(extent.offset, extent.size)


@dataclass(frozen=True)
class Wave:
    size: int
    codec: int
    channels: int
    rate: int
    alignment: int
    samples: int
    delay: int
    loop: tuple | None
    chunks: tuple

    @property
    def format(self):
        return (self.codec, self.channels, self.rate, self.alignment)


def riff(read, offset, limit, *, allow_plus=False):
    """Read bounded metadata only; never load the audio payload while listing."""
    require(limit >= 12, 'Truncated RIFF audio.')
    header = read(offset, 12)
    require(header[:4] == b'RIFF' and header[8:] == b'WAVE', 'Invalid RIFF/WAVE audio header.')
    size = struct.unpack_from('<I', header, 4)[0]+8
    require(12 <= size <= limit, 'RIFF audio exceeds its allocated extent.')
    pos, chunks, seen = 12, [], {}
    while pos < size:
        require(pos+8 <= size and len(chunks) < 64, 'Invalid RIFF chunk table.')
        tag, length = struct.unpack('<4sI', read(offset+pos, 8))
        end = pos+8+length+(length & 1)
        require(end <= size, 'Truncated RIFF chunk.')
        if tag in (b'fmt ', b'fact', b'data', b'smpl'):
            require(tag not in seen, 'Duplicate RIFF audio metadata.')
            seen[tag] = (pos+8, length)
        chunks.append((tag, pos, end))
        pos = end
    require(b'fmt ' in seen and b'data' in seen, 'RIFF audio needs format and data chunks.')
    p, n = seen[b'fmt ']
    require(16 <= n <= 64, 'Unsupported RIFF format header.')
    fmt = read(offset+p, n)
    codec, channels, rate, average, alignment, bits = struct.unpack_from('<HHIIHH', fmt)
    require(channels in (1, 2) and rate == 44100 and alignment > 0 and seen[b'data'][1] > 0,
            'Unsupported MX audio format.')
    if channels == 1:
        # The first mono ATRAC3plus record is the voice boundary, not editable BGM.
        require(codec == 0xfffe, 'Unrecognized MX voice boundary.')
        return Wave(size, codec, channels, rate, alignment, 0, 0, None, tuple(chunks))
    plus = allow_plus and codec == 0xfffe
    if plus:
        require(n == 52 and bits == 0 and struct.unpack_from('<H', fmt, 16)[0] == 34
                and fmt[24:40] == bytes.fromhex('bfaa23e958cb7144a119fffa01e4ce62')
                and alignment in (280, 376, 560, 744, 2048), 'Unsupported stereo ATRAC3plus format.')
    else:
        require(codec == 0x270 and alignment in (192, 304, 384) and bits == 0 and n == 32
                and struct.unpack_from('<H', fmt, 16)[0] == 14, 'Use compatible stereo ATRAC3 RIFF audio (.at3), not PCM WAV or MP3.')
    require(size <= 32*1024*1024, 'This music entry is larger than the supported MX BGM allocation.')
    require(b'fact' in seen and seen[b'fact'][1] == (12 if plus else 8), 'ATRAC sample count and encoder delay metadata are required.')
    facts = struct.unpack('<'+'I'*(seen[b'fact'][1]//4), read(offset+seen[b'fact'][0], seen[b'fact'][1]))
    samples, delay = facts[0], facts[-1]
    data_size = seen[b'data'][1]
    require(data_size % alignment == 0 and 0 < samples and delay <= (8192 if plus else 4096)
            and samples+delay <= data_size//alignment*(2048 if plus else 1024), 'ATRAC sample count/delay does not match the encoded blocks.')
    loop = None
    if b'smpl' in seen:
        p, n = seen[b'smpl']
        require(n in (36, 60), 'Only one forward audio loop is supported.')
        values = struct.unpack('<'+'I'*(n//4), read(offset+p, n))
        require(values[7] in (0, 1) and n == 36+values[7]*24 and values[8] in (0, 24), 'Invalid RIFF loop metadata.')
        if values[7]:
            require(values[10] == 0 and values[13] == 0 and values[14] == 0
                    and delay <= values[11] <= values[12] < samples+delay, 'Loop points exceed the decoded music or use an unsupported loop type.')
            loop = (values[11]-delay, values[12]-delay+1)
    return Wave(size, codec, channels, rate, alignment, samples, delay, loop, tuple(chunks))


@dataclass(frozen=True)
class Track:
    id: int
    row: tuple
    slot_bytes: int
    audio: Wave

    @property
    def label(self):
        return 'Track {}'.format(self.id) + (' — Title screen' if self.id == 81 else '')


@dataclass(frozen=True)
class Image:
    path: Path
    identity: tuple
    archive: Extent
    database: Extent
    voice_offset: int
    tracks: tuple

    def track(self, track_id):
        return next((t for t in self.tracks if t.id == track_id), None)


def inspect(path, cancel=None, progress=None):
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink(), 'Choose a plain local MX Portable ISO file.')
    identity = stamp(path.stat())
    report(progress, 'Reading MX Portable music tracks', None)
    with path.open('rb') as stream:
        require(stamp(os.fstat(stream.fileno())) == identity, 'The input ISO changed. Load tracks again.')
        iso = Iso(stream, cancel)
        require(iso.file('/UMD_DATA.BIN', 4096).split(b'|', 1)[0] == b'ULJS-00041', 'This is not MX Portable (ULJS-00041).')
        require(sfo_text(iso.file('/PSP_GAME/PARAM.SFO', 1024*1024)).get('DISC_ID') == 'ULJS00041', 'The PSP disc ID is not MX Portable.')
        db = iso.file(DATABASE, 4*1024*1024)
        require(len(db) >= ROWS+ROW_COUNT*16 and db[TABLE:TABLE+4] == b'SSTM'
                and struct.unpack_from('<4I', db, TABLE+4) == (1, 2, 32, 32)
                and struct.unpack_from('<I', db, TABLE+20)[0] == ROW_COUNT
                and struct.unpack_from('<I', db, TABLE+24)[0] == 32+ROW_COUNT*16
                and db[0x1b330c:0x1b3310] == b'Bgm ' and struct.unpack_from('<II', db, 0x1b3310) == (1388, ROW_COUNT)
                and db[0x1b3878:0x1b387c] == b'Strg', 'Unsupported or incomplete MX audio table.')
        name_size, names = struct.unpack_from('<II', db, 0x1b387c)
        require(12+names*4 <= name_size and 0x1b3878+name_size <= len(db), 'Invalid MX name-table bounds.')
        require(ARCHIVE in iso.files, 'The MX music archive is missing.')
        archive = iso.files[ARCHIVE]
        require(0 < archive.size <= 512*1024*1024, 'Unsupported MX stream archive size.')
        rows = [(i, struct.unpack_from('<4I', db, ROWS+i*16)) for i in range(ROW_COUNT)]
        active = [(i, row) for i, row in rows if row[0] and row[1] != 0xffffffff]
        require(len(active) == 79, 'Expected 79 active MX music tracks; this audio table is unsupported.')
        require(len({row[1] for _, row in active}) == len(active), 'Shared music slots are unsupported.')
        physical, pos, voice = {}, 0, None
        while pos < archive.size:
            check_cancel(cancel)
            header = iso.read(archive.offset+pos, min(SECTOR, archive.size-pos))
            if header[:4] != b'RIFF':
                require(len(header) == SECTOR and not any(header), 'Unrecognized occupied data in the music archive.')
                pos += SECTOR
                continue
            audio = riff(iso.read, archive.offset+pos, archive.size-pos)
            if audio.channels == 1:
                voice = pos
                break
            physical[pos] = audio
            pos += rounded(audio.size)
        require(voice is not None, 'Cannot establish the MX voice boundary safely.')
        require(set(physical) == {row[1] for _, row in active}, 'Missing, overlapping or unsupported music slots.')
        positions = sorted(physical)+[voice]
        capacities = {p: min(rounded(physical[p].size), following-p, voice-p, archive.size-p)
                      for p, following in zip(positions, positions[1:])}
        tracks = []
        for i, row in active:
            audio = physical[row[1]]
            require(row[1] % SECTOR == 0 and row[2] == audio.size and row[2] <= capacities[row[1]],
                    'Track {} has an inconsistent RIFF length or overlapping allocation.'.format(i))
            tracks.append(Track(i, row, capacities[row[1]], audio))
        require(stamp(os.fstat(stream.fileno())) == identity and stamp(path.stat()) == identity,
                'The input ISO changed. Load tracks again.')
    report(progress, 'Found 79 MX Portable music tracks', 1)
    return Image(path, identity, archive, iso.files[DATABASE], voice, tuple(tracks))


def selected(path, track_id, expected, cancel, progress):
    image = inspect(path, cancel, progress)
    require(expected is None or image == expected, 'The input ISO changed since listing. Load tracks again.')
    track = image.track(track_id)
    require(track is not None, 'Select an active music track.')
    return image, track


def prepare_audio(path, track, loop='keep', loop_start=0, loop_end=None, *, parse=riff):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), 'Select a local ATRAC3 RIFF file.')
    before = stamp(path.stat())
    # One small smpl chunk can be removed/replaced, but no unbounded file reads.
    require(before[2] <= track.slot_bytes+128, 'The replacement is too large for this track’s existing slot.')
    with path.open('rb') as stream:
        data = stream.read(track.slot_bytes+129)
    require(stamp(path.stat()) == before and len(data) == before[2], 'Replacement audio changed during reading.')
    audio = parse(lambda p, n: data[p:p+n], 0, len(data))
    require(audio.size == len(data), 'The replacement has data beyond its RIFF extent.')
    require(audio.format == track.audio.format, 'Replacement codec, channels, sample rate and block size must match the selected track.')
    require(loop in ('keep', 'none', 'whole', 'custom'), 'Unknown loop setting.')
    if loop != 'keep':
        tags = [tag for tag, _, _ in audio.chunks if tag != b'smpl']
        chunks = [data[start:end] for tag, start, end in audio.chunks if tag != b'smpl']
        if loop != 'none':
            start, end = (0, audio.samples) if loop == 'whole' else (loop_start, loop_end)
            require(type(start) is int and type(end) is int and 0 <= start < end <= audio.samples,
                    'Loop start/end must fall within the replacement music.')
            smpl = struct.pack('<15I', 0, 0, round(1e9/audio.rate), 60, 0, 0, 0, 1, 0,
                               0, 0, start+audio.delay, end+audio.delay-1, 0, 0)
            chunks.insert(tags.index(b'data'), b'smpl'+struct.pack('<I', len(smpl))+smpl)
        body = b'WAVE'+b''.join(chunks)
        data = b'RIFF'+struct.pack('<I', len(body))+body
    require(len(data) <= track.slot_bytes, 'The replacement is too large for this track’s existing slot. Use shorter compatible audio.')
    parse(lambda p, n: data[p:p+n], 0, len(data))
    return data


def extract(source, track_id, output, *, expected=None, cancel=None, progress=None):
    output = output_path(output, (source,))
    image, track = selected(source, track_id, expected, cancel, progress)
    require(shutil.disk_usage(output.parent).free >= track.audio.size+1024*1024, 'Not enough free space to extract this track.')
    with tempfile.TemporaryDirectory(prefix='.retro-bgm-', dir=output.parent) as folder:
        temporary = Path(folder)/'track.part'
        with image.path.open('rb') as src, temporary.open('wb') as dst:
            src.seek(image.archive.offset+track.row[1])
            remaining, digest = track.audio.size, hashlib.sha256()
            while remaining:
                check_cancel(cancel)
                block = src.read(min(1024*1024, remaining))
                require(block, 'The source music is truncated.')
                dst.write(block); digest.update(block); remaining -= len(block)
            require(stamp(os.fstat(src.fileno())) == image.identity and stamp(image.path.stat()) == image.identity,
                    'The input ISO changed during extraction.')
        require(sha256_file(temporary, cancel) == digest.hexdigest(), 'Extracted audio failed verification.')
        check_cancel(cancel)
        publish_output(temporary, output)
    report(progress, 'Music extracted', 1)
    return output


def _verify_copy(source, temporary, size, changes, source_hash, cancel, progress, append=b''):
    original, output = hashlib.sha256(), hashlib.sha256()
    with source.open('rb') as src, temporary.open('rb') as dst:
        position = 0
        while position < size:
            check_cancel(cancel)
            block = src.read(min(1024*1024, size-position))
            require(block, 'The source ISO changed during verification.')
            original.update(block)
            expected = bytearray(block)
            for offset, replacement in changes:
                start, end = max(position, offset), min(position+len(block), offset+len(replacement))
                if start < end:
                    expected[start-position:end-position] = replacement[start-offset:end-offset]
            actual = dst.read(len(block))
            require(actual == expected, 'ISO verification failed: bytes outside the requested music edit changed.')
            output.update(actual); position += len(block)
            report(progress, 'Verifying the complete ISO', 0.45+0.5*position/size)
        for offset in range(0, len(append), 1024*1024):
            check_cancel(cancel)
            expected = append[offset:offset+1024*1024]
            actual = dst.read(len(expected))
            require(actual == expected, 'The appended music or playback adapter failed verification.')
            output.update(actual)
        require(not src.read(1) and not dst.read(1) and original.hexdigest() == source_hash,
                'The original ISO changed during replacement. No output was saved.')
    return output.hexdigest()


def replace(source, track_id, replacement, output, *, expected=None, loop='keep', loop_start=0,
            loop_end=None, cancel=None, progress=None):
    output = output_path(output, (source, replacement))
    image, track = selected(source, track_id, expected, cancel, progress)
    size = image.identity[2]
    require(shutil.disk_usage(output.parent).free >= size+64*1024*1024, 'Not enough free space for a new ISO copy.')
    data = prepare_input(replacement, track, output.parent, loop, loop_start, loop_end, cancel, progress)
    changes = ((image.archive.offset+track.row[1], data+bytes(track.slot_bytes-len(data))),
               (image.database.offset+ROWS+track_id*16+8, struct.pack('<I', len(data))))
    with tempfile.TemporaryDirectory(prefix='.retro-bgm-', dir=output.parent) as folder:
        temporary = Path(folder)/'disc.part'
        original = hashlib.sha256()
        with image.path.open('rb') as src, temporary.open('wb') as dst:
            require(stamp(os.fstat(src.fileno())) == image.identity, 'The input ISO changed. Load tracks again.')
            copied = 0
            while copied < size:
                check_cancel(cancel)
                block = src.read(min(1024*1024, size-copied))
                require(block, 'The source ISO was truncated.')
                dst.write(block); original.update(block); copied += len(block)
                report(progress, 'Copying the original ISO', 0.4*copied/size)
            require(stamp(os.fstat(src.fileno())) == image.identity, 'The input ISO changed while copying.')
        with temporary.open('r+b') as dst:
            for offset, content in changes:
                check_cancel(cancel)
                dst.seek(offset); dst.write(content)
            dst.flush(); os.fsync(dst.fileno())
        verified = _verify_copy(image.path, temporary, size, changes, original.hexdigest(), cancel, progress)
        reopened = inspect(temporary, cancel)
        require(reopened.archive == image.archive and reopened.database == image.database
                and reopened.voice_offset == image.voice_offset and reopened.track(track_id).audio.size == len(data),
                'The resulting ISO failed music-table readback verification.')
        require(stamp(image.path.stat()) == image.identity, 'The input ISO changed before completion.')
        check_cancel(cancel)
        publish_output(temporary, output)
    report(progress, 'Custom music ISO verified', 1)
    return dict(output=output, source_sha256=original.hexdigest(), output_sha256=verified,
                track_id=track_id, audio_bytes=len(data), audio_sha256=hashlib.sha256(data).hexdigest())


def prepare_input(path, track, workspace_parent, loop='keep', loop_start=0, loop_end=None,
                  cancel=None, progress=None):
    from . import bgm_audio
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink(), 'Select a local audio or video file.')
    check_cancel(cancel)
    if bgm_audio.prepared_atrac(path):
        return prepare_audio(path, track, loop, loop_start, loop_end)
    before = stamp(path.stat())
    pcm_limit = (track.slot_bytes//track.audio.alignment+4)*1024*4
    require(shutil.disk_usage(workspace_parent).free >= 2*pcm_limit+track.slot_bytes+64*1024*1024,
            'Not enough free space for temporary audio conversion.')
    with tempfile.TemporaryDirectory(prefix='.retro-audio-', dir=workspace_parent) as temporary:
        converted = bgm_audio.convert(path, track, Path(temporary), cancel, progress)
        require(stamp(path.stat()) == before, 'The input audio changed during conversion.')
        data = prepare_audio(converted, track, loop, loop_start, loop_end)
        check_cancel(cancel)
        return data
