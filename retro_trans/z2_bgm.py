"""In-slot, authenticated music edits for the two Japanese PSP Z2 discs."""
from dataclasses import dataclass, replace as evolve
from functools import partial
import hashlib
import os
from pathlib import Path
import shutil
import struct
import tempfile

from . import mx_bgm, bgm_audio
from .core import check_cancel, output_path, publish_output, report, sha256_file
from .mx_bgm import Iso, Extent, require, stamp
from .psp_pgd import Archive
from .z3_saves import sfo_text

ARCHIVE = '/PSP_GAME/INSDIR/DATA001.BIN'
TITLE_TRACKS = {'ULJS00379': 96, 'ULJS00460': 126}
PROFILES = {
    'ULJS00379': ('SRW Z2 Hakai-hen', 97, 104086112,
        '74298d68137cac3efd9945729a254d29d42fe3fcb887f276b3626b27f450d96d',
        '9efd9b86ff73a7dc21a962141ca33c051d5e4ff4f7c7b2c68b65721e2182eb5d'),
    'ULJS00460': ('SRW Z2 Saisei-hen', 129, 148344928,
        '1540e0a7cf9eab578b627030d1feca609c0320e122e0ec6e344a258279f2503a',
        '57452add957f07aa16f2051a97ff9c759a4fb66ae560422915007e084b3f95c6'),
}
riff = partial(mx_bgm.riff, allow_plus=True)
GUIDE = ('Select a Japanese SRW Z2 Hakai-hen (ULJS-00379) or Saisei-hen (ULJS-00460) ISO. '
         'Tracks are numbered by their position in the music archive. Title-screen tracks are 96 and 126 respectively. '
         'Extract a track to identify it.\n\n'
         'Choose WAV, MP3, FLAC, M4A or other supported audio; conversion runs offline. '
         'Prepared stereo ATRAC3plus RIFF (.at3) is also accepted. Other audio converts to ATRAC3plus. '
         'The replacement must fit the original song slot; use shorter audio if needed. '
         'Loop settings use seconds. Multiple tracks can be replaced by selecting the previous output.\n\n'
         'The game can disable looping for one-shot cues; RIFF loop settings do not override that game behavior.\n\n'
         'The encrypted archive and its integrity checks are rebuilt without changing its size, '
         'track positions, voices, or game executable. Existing PSP data installations may contain '
         'the old music: use the new ISO without installed game data, or reinstall game data from it. '
         'Do not delete saved games. Physical PSP playback has not been tested.\n\n'+mx_bgm.UPDATE_WARNING)


@dataclass(frozen=True)
class Track:
    id: int
    offset: int
    slot_bytes: int
    audio: mx_bgm.Wave
    title: bool = False

    @property
    def label(self):
        return 'Track {}'.format(self.id)+(' — Title screen' if self.title else '')


@dataclass(frozen=True)
class Image:
    path: Path
    identity: tuple
    archive: Extent
    disc_id: str
    name: str
    tracks: tuple

    def track(self, track_id):
        return next((t for t in self.tracks if t.id == track_id), None)


def inspect(path, cancel=None, progress=None):
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink(), 'Choose a plain local Z2 ISO.')
    identity = stamp(path.stat())
    report(progress, 'Reading Z2 music tracks', None)
    with path.open('rb') as stream:
        require(stamp(os.fstat(stream.fileno())) == identity, 'The input ISO changed. Load tracks again.')
        iso = Iso(stream, cancel)
        sfo = sfo_text(iso.file('/PSP_GAME/PARAM.SFO', 1024*1024))
        disc_id = sfo.get('DISC_ID')
        require(disc_id in PROFILES, 'This is not a supported Z2 PSP disc.')
        name, count, size, executable_hash, layout_hash = PROFILES[disc_id]
        require(iso.file('/UMD_DATA.BIN', 4096).split(b'|', 1)[0].replace(b'-', b'').decode('ascii') == disc_id
                and sfo.get('DISC_VERSION') == '1.01', 'Unsupported or inconsistent Z2 disc version.')
        require(sha256(iso.file('/PSP_GAME/SYSDIR/EBOOT.BIN', 8*1024*1024)) == executable_hash,
                'This Z2 executable has not been validated for music replacement. Use the supported Japanese disc.')
        require(ARCHIVE in iso.files, 'The Z2 music archive is missing.')
        extent = iso.files[ARCHIVE]
        require(iso.extents.count((extent.offset, extent.offset+mx_bgm.rounded(extent.size))) == 1,
                'The Z2 music archive shares an ISO allocation with another file.')
        archive = Archive(iso.read, iso.files[ARCHIVE], cancel)
        require(archive.size == size, 'Unsupported Z2 music archive layout.')
        tracks, pos = [], 0
        for number in range(count):
            check_cancel(cancel)
            audio = riff(archive.read, pos, archive.size-pos)
            require(audio.channels == 2, 'Unexpected non-stereo data in the Z2 music archive.')
            tracks.append(Track(number+1, pos, audio.size, audio, number+1 == TITLE_TRACKS[disc_id]))
            end = (pos+audio.size+15)//16*16
            require(not any(archive.read(pos+audio.size, end-pos-audio.size)), 'Invalid Z2 music padding.')
            pos = end
        require(pos == size and sha256(b''.join(struct.pack('<II', t.offset, t.slot_bytes) for t in tracks)) == layout_hash,
                'Z2 music slot positions or lengths are unsupported.')
        require(stamp(os.fstat(stream.fileno())) == identity and stamp(path.stat()) == identity,
                'The input ISO changed. Load tracks again.')
    report(progress, '{}: {} tracks'.format(name, count), 1)
    return Image(path, identity, iso.files[ARCHIVE], disc_id, name, tuple(tracks))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def selected(source, track_id, expected, cancel, progress):
    image = inspect(source, cancel, progress)
    require(expected is None or image == expected, 'The ISO changed since listing. Load tracks again.')
    track = image.track(track_id)
    require(track is not None, 'Select a Z2 music track.')
    return image, track


def extract(source, track_id, output, *, expected=None, cancel=None, progress=None):
    output = output_path(output, (source,))
    image, track = selected(source, track_id, expected, cancel, progress)
    require(shutil.disk_usage(output.parent).free >= track.slot_bytes+1024*1024, 'Not enough space to extract music.')
    with tempfile.TemporaryDirectory(prefix='.retro-z2-', dir=output.parent) as folder:
        temporary = Path(folder)/'track.part'
        with image.path.open('rb') as src:
            require(stamp(os.fstat(src.fileno())) == image.identity, 'The source ISO changed.')
            archive = Archive(Iso(src, cancel).read, image.archive, cancel)
            data = archive.read(track.offset, track.audio.size)
        temporary.write_bytes(data)
        require(sha256_file(temporary, cancel) == sha256(data) and stamp(image.path.stat()) == image.identity,
                'Music extraction verification failed.')
        check_cancel(cancel)
        publish_output(temporary, output)
    report(progress, 'Music extracted', 1)
    return output


def prepare_input(path, track, parent, loop, loop_start, loop_end, cancel, progress):
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink(), 'Choose a local audio file.')
    before = stamp(path.stat())
    with path.open('rb') as stream:
        header = stream.read(36)
    prepared = header[:4] == b'RIFF' and header[8:16] == b'WAVEfmt ' and header[20:22] == b'\xfe\xff'
    if prepared:
        require(before[2] <= track.slot_bytes+128, 'The replacement is too large for this music slot.')
        with path.open('rb') as stream:
            def read(pos, size):
                stream.seek(pos)
                return stream.read(size)
            audio = riff(read, 0, before[2])
        require(audio.channels == 2 and audio.codec == 0xfffe, 'Z2 replacement music must be stereo ATRAC3plus.')
        if any(tag == b'JUNK' for tag, _, _ in audio.chunks):
            with path.open('rb') as stream:
                raw = stream.read(track.slot_bytes+129)
            require(len(raw) == before[2] and stamp(path.stat()) == before, 'The replacement audio changed while reading.')
            body = b'WAVE'+b''.join(raw[start:end] for tag, start, end in audio.chunks if tag != b'JUNK')
            with tempfile.TemporaryDirectory(prefix='.retro-audio-', dir=parent) as folder:
                unpadded = Path(folder)/'input.at3'
                unpadded.write_bytes(b'RIFF'+struct.pack('<I', len(body))+body)
                data = mx_bgm.prepare_audio(unpadded, evolve(track, audio=audio), loop, loop_start, loop_end, parse=riff)
        else:
            data = mx_bgm.prepare_audio(path, evolve(track, audio=audio), loop, loop_start, loop_end, parse=riff)
    else:
        require(shutil.disk_usage(parent).free >= track.slot_bytes*10+64*1024*1024,
                'Not enough free space for Z2 audio conversion.')
        with tempfile.TemporaryDirectory(prefix='.retro-audio-', dir=parent) as folder:
            converted = bgm_audio.convert_plus(path, track.slot_bytes-8, Path(folder), cancel, progress)
            encoded = converted.read_bytes()
            audio = riff(lambda p, n: encoded[p:p+n], 0, len(encoded))
            data = mx_bgm.prepare_audio(converted, evolve(track, audio=audio), loop, loop_start, loop_end, parse=riff)
    require(stamp(path.stat()) == before, 'The replacement audio changed during conversion.')
    gap = track.slot_bytes-len(data)
    require(gap == 0 or gap >= 8, 'The song leaves too little room for archive padding. Use slightly shorter audio.')
    if gap:
        data = data[:4]+struct.pack('<I', track.slot_bytes-8)+data[8:]+b'JUNK'+struct.pack('<I', gap-8)+bytes(gap-8)
    riff(lambda p, n: data[p:p+n], 0, len(data))
    check_cancel(cancel)
    return data


def replace(source, track_id, replacement, output, *, expected=None, loop='keep', loop_start=0,
            loop_end=None, cancel=None, progress=None):
    output = output_path(output, (source, replacement))
    image, track = selected(source, track_id, expected, cancel, progress)
    size = image.identity[2]
    require(shutil.disk_usage(output.parent).free >= size+64*1024*1024, 'Not enough free space for a new ISO copy.')
    data = prepare_input(replacement, track, output.parent, loop, loop_start, loop_end, cancel, progress)
    with tempfile.TemporaryDirectory(prefix='.retro-z2-', dir=output.parent) as folder:
        temporary = Path(folder)/'disc.part'
        digest = hashlib.sha256()
        with image.path.open('rb') as src, temporary.open('wb') as dst:
            require(stamp(os.fstat(src.fileno())) == image.identity, 'The source ISO changed.')
            archive = Archive(Iso(src, cancel).read, image.archive, cancel)
            changes = archive.changes(track.offset, data)
            src.seek(0)
            copied = 0
            while copied < size:
                check_cancel(cancel)
                block = src.read(min(1024*1024, size-copied))
                require(block, 'The source ISO was truncated.')
                dst.write(block); digest.update(block); copied += len(block)
                report(progress, 'Copying the original ISO', .4*copied/size)
            require(stamp(os.fstat(src.fileno())) == image.identity, 'The source ISO changed while copying.')
        with temporary.open('r+b') as dst:
            for offset, content in changes:
                check_cancel(cancel)
                dst.seek(offset); dst.write(content)
            dst.flush(); os.fsync(dst.fileno())
        verified = mx_bgm._verify_copy(image.path, temporary, size, changes, digest.hexdigest(), cancel, progress)
        reopened = inspect(temporary, cancel)
        require(reopened.disc_id == image.disc_id and reopened.archive == image.archive
                and reopened.track(track_id).audio == riff(lambda p, n: data[p:p+n], 0, len(data)),
                'The resulting Z2 ISO failed music readback verification.')
        with temporary.open('rb') as src:
            archive = Archive(Iso(src, cancel).read, image.archive, cancel)
            require(archive.read(track.offset, len(data)) == data, 'Z2 encrypted music readback failed.')
        require(stamp(image.path.stat()) == image.identity, 'The source ISO changed before completion.')
        check_cancel(cancel)
        publish_output(temporary, output)
    report(progress, 'Custom Z2 music ISO verified', 1)
    return dict(output=output, source_sha256=digest.hexdigest(), output_sha256=verified,
                track_id=track_id, audio_bytes=len(data), audio_sha256=sha256(data))
