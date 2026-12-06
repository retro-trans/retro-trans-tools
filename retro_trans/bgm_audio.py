"""Offline audio conversion using separately executable, verified native tools."""
import json
import os
from pathlib import Path
import platform
import struct
import subprocess
import tempfile
import time
import wave

from .core import PatchError, check_cancel, report, sha256_file

FORMATS = '*.at3 *.wav *.mp3 *.flac *.m4a *.aac *.ogg *.opus *.aif *.aiff *.wma *.mp4 *.mkv *.webm *.avi'
BITRATES = {192: 64, 304: 102, 384: 128}


def refresh_packaged_manifest(root):
    """Build-time only: record executable bytes after dependency rewriting/signing."""
    path = Path(root)/'manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    for name in manifest['sha256']:
        if Path(name).name != name or name in ('.', '..'):
            raise ValueError('Invalid audio engine name')
        manifest['sha256'][name] = sha256_file(Path(root)/name)
    path.write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')


def native_root():
    machine = platform.machine().lower()
    machine = {'amd64': 'x86_64', 'aarch64': 'arm64'}.get(machine, machine)
    return Path(__file__).parent/'resources/native/audio'/f'{platform.system().lower()}-{machine}'


def engines(cancel=None):
    root = native_root()
    suffix = '.exe' if os.name == 'nt' else ''
    names = ('ffmpeg'+suffix, 'atracdenc'+suffix)
    try:
        manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
        hashes = manifest['sha256']
        if manifest['schema_version'] != 1 or not all(name in hashes for name in names):
            raise ValueError()
        for name, digest in hashes.items():
            if Path(name).name != name or name in ('.', '..'):
                raise ValueError()
            path = root/name
            if path.is_symlink() or not path.is_file() or sha256_file(path, cancel) != digest:
                raise ValueError()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PatchError('The audio conversion tools are missing or damaged in this build. '
                         'Use a build with bundled music conversion tools.') from exc
    return tuple(root/name for name in names)


def run(command, output, limit, label, cancel=None, progress=None):
    """Bound output and runtime; cancellation kills only the child we created."""
    check_cancel(cancel)
    report(progress, label, None)
    with tempfile.TemporaryFile() as errors:
        try:
            child = subprocess.Popen([str(arg) for arg in command], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=errors,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as exc:
            raise PatchError('Could not start the bundled audio converter: '+str(exc)) from exc
        deadline = time.monotonic()+1800
        try:
            while child.poll() is None:
                check_cancel(cancel)
                if output.exists() and output.stat().st_size > limit:
                    raise PatchError('The replacement exceeds the allowed audio size or duration. Choose shorter audio.')
                if time.monotonic() > deadline:
                    raise PatchError('Audio conversion timed out. Try a shorter or different audio file.')
                time.sleep(.05)
            check_cancel(cancel)
            if child.returncode:
                errors.seek(0)
                detail = errors.read(2048).decode('utf-8', errors='replace').strip()
                raise PatchError('Audio conversion failed. Choose a supported, readable audio file. '+detail)
            if not output.is_file() or output.stat().st_size > limit:
                raise PatchError('Audio conversion produced an empty or oversized file.')
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()


def prepared_atrac(path):
    """Recognize ATRAC RIFF by content, including files with a .wav extension."""
    if path.suffix.lower() == '.at3':
        return True
    with path.open('rb') as src:
        header = src.read(12)
        if header[:4] != b'RIFF' or header[8:] != b'WAVE':
            return False
        limit, pos = min(path.stat().st_size, int.from_bytes(header[4:8], 'little')+8), 12
        for _ in range(64):
            if pos+8 > limit:
                break
            src.seek(pos)
            tag, size = struct.unpack('<4sI', src.read(8))
            if size > limit-pos-8:
                break
            if tag == b'fmt ' and size >= 2:
                return src.read(2) == b'\x70\x02'
            pos += 8+size+(size & 1)
    return False


def convert(source, track, folder, cancel=None, progress=None):
    """Decode a bounded duration, encode to the target block size, keep exact PCM length."""
    ffmpeg, encoder = engines(cancel)
    pcm, padded, encoded = folder/'decoded.wav', folder/'encoder.wav', folder/'encoded.at3'
    # Decode beyond the most generous possible slot duration. Reaching this cap
    # means rejection, never silently saving a truncated song. Final byte size
    # (including loop metadata and encoder tail) is checked by prepare_audio.
    cap = (track.slot_bytes//track.audio.alignment+4)*1024
    command = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-xerror', '-n',
        '-protocol_whitelist', 'file',
        '-format_whitelist', 'wav,mp3,flac,mov,aac,ogg,aiff,asf,matroska,webm,avi',
        '-i', source, '-map', '0:a:0', '-vn', '-sn', '-dn', '-map_metadata', '-1',
        '-t', format(cap/44100, '.9f'), '-ac', '2', '-ar', '44100',
        '-c:a', 'pcm_s16le', '-bitexact', '-f', 'wav', pcm]
    run(command, pcm, cap*4+4096, 'Converting audio to 44,100 Hz stereo', cancel, progress)
    try:
        with wave.open(str(pcm), 'rb') as audio:
            samples = audio.getnframes()
            if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()) != (2, 44100, 2):
                raise ValueError()
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        raise PatchError('The audio decoder did not produce valid stereo PCM.') from exc
    if samples <= 0 or samples >= cap-1:
        raise PatchError('The replacement is empty or too long for this track’s existing slot. Choose shorter audio.')
    # The encoder's PCM reader processes full blocks and needs look-ahead. Feed
    # a zero tail so short/non-aligned inputs are not cut off; remove the surplus
    # encoded tail below, using the known original sample count and codec delay.
    with wave.open(str(pcm), 'rb') as src, wave.open(str(padded), 'wb') as dst:
        dst.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
        while block := src.readframes(65536):
            check_cancel(cancel)
            dst.writeframesraw(block)
        dst.writeframesraw(bytes(4096*4))
    pcm.unlink()
    run([encoder, '-e', 'atrac3', '--bitrate='+str(BITRATES[track.audio.alignment]),
         '--container', 'riff', '-i', padded, '-o', encoded], encoded, track.slot_bytes+8192,
        'Encoding music for the selected MX track', cancel, progress)
    # Pinned atracdenc writes padded frame capacity into fact.total_samples.
    # Record the known, decoded input length instead; retain its 1024-sample delay.
    # Check the encoder's exact header layout before touching generated metadata.
    with encoded.open('r+b') as audio:
        header = audio.read(76)
        if (len(header) != 76 or header[:4] != b'RIFF' or header[8:16] != b'WAVEfmt '
                or header[52:60] != b'fact\x08\x00\x00\x00' or header[68:72] != b'data'
                or struct.unpack_from('<I', header, 64)[0] != 1024):
            raise PatchError('The encoder produced unexpected ATRAC3 metadata.')
        alignment = struct.unpack_from('<H', header, 32)[0]
        needed = (samples+1024+1023)//1024*alignment
        available = struct.unpack_from('<I', header, 72)[0]
        if alignment != track.audio.alignment or available < needed or encoded.stat().st_size != 76+available:
            raise PatchError('The encoder produced incomplete or incompatible ATRAC3 frames.')
        audio.seek(4)
        audio.write(struct.pack('<I', 68+needed))
        audio.seek(60)
        audio.write(struct.pack('<I', samples))
        audio.seek(72)
        audio.write(struct.pack('<I', needed))
        audio.truncate(76+needed)
    return encoded


def convert_plus(source, slot_bytes, folder, cancel=None, progress=None):
    """Pinned ATRAC3plus encoder: 2048-byte frames, 2048 samples per frame.

    Its fixed-rate encoder has 4096 samples of priming plus the codec's 368
    samples. Sony RIFF expresses these as fact offsets 4096 and 4280; the PSP
    adds the remaining 184 samples. Keep a zero tail for look-ahead and trim
    encoded capacity, never the user's song.
    """
    ffmpeg, encoder = engines(cancel)
    pcm, padded, encoded = folder/'decoded.wav', folder/'encoder.wav', folder/'encoded.at3'
    cap = slot_bytes//2048*2048+2048
    command = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-xerror', '-n',
        '-protocol_whitelist', 'file', '-format_whitelist', 'wav,mp3,flac,mov,aac,ogg,aiff,asf,matroska,webm,avi',
        '-i', source, '-map', '0:a:0', '-vn', '-sn', '-dn', '-map_metadata', '-1',
        '-t', format(cap/44100, '.9f'), '-ac', '2', '-ar', '44100',
        '-c:a', 'pcm_s16le', '-bitexact', '-f', 'wav', pcm]
    run(command, pcm, cap*4+4096, 'Converting Z2 music to 44,100 Hz stereo', cancel, progress)
    try:
        with wave.open(str(pcm), 'rb') as src, wave.open(str(padded), 'wb') as dst:
            dst.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
            samples = src.getnframes()
            if (src.getnchannels(), src.getframerate(), src.getsampwidth()) != (2, 44100, 2):
                raise ValueError()
            needed = (samples+4464+2047)//2048*2048
            if samples <= 0 or samples >= cap-1 or needed+176 > slot_bytes:
                raise PatchError('This song is too long for the Z2 slot after ATRAC3plus conversion. '
                                 'Use shorter audio or a prepared compatible ATRAC3plus file.')
            while block := src.readframes(65536):
                check_cancel(cancel)
                dst.writeframesraw(block)
            dst.writeframesraw(bytes(8192*4))
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        raise PatchError('The audio decoder did not produce valid stereo PCM.') from exc
    run([encoder, '-e', 'atrac3plus', '--container', 'riff', '-i', padded, '-o', encoded],
        encoded, slot_bytes+32768, 'Encoding Z2 ATRAC3plus music', cancel, progress)
    with encoded.open('rb') as src:
        header = src.read(80)
        if (len(header) != 80 or header[:4] != b'RIFF' or header[8:20] != b'WAVEfmt \x28\0\0\0'
                or struct.unpack_from('<HHIIHHH', header, 20) != (0xfffe, 2, 44100, 44100, 2048, 16, 22)
                or header[44:60] != bytes.fromhex('bfaa23e958cb7144a119fffa01e4ce62')
                or header[60:68] != b'fact\x04\0\0\0' or header[72:76] != b'data'
                or encoded.stat().st_size != 80+struct.unpack_from('<I', header, 76)[0]):
            raise PatchError('The ATRAC3plus encoder produced unexpected metadata.')
        payload = src.read(needed)
    if len(payload) != needed:
        raise PatchError('The ATRAC3plus encoder produced incomplete audio.')
    fmt = struct.pack('<HHIIHHHHI', 0xfffe, 2, 44100, 44100, 2048, 0, 34, 2048, 3)
    fmt += bytes.fromhex('bfaa23e958cb7144a119fffa01e4ce62')+struct.pack('<H', 1)+b'\x28\xff'+bytes(8)
    body = b'WAVEfmt '+struct.pack('<I', 52)+fmt
    body += b'fact'+struct.pack('<4I', 12, samples, 4096, 4280)
    body += b'data'+struct.pack('<I', len(payload))+payload
    encoded.write_bytes(b'RIFF'+struct.pack('<I', len(body))+body)
    check_cancel(cancel)
    return encoded
