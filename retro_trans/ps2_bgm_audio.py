"""Offline mono SPU ADPCM encoding for the PS2 streaming adapters."""
from array import array
from pathlib import Path
import sys
import wave

from . import bgm_audio
from .core import check_cancel, report
from .mx_bgm import require, stamp
from .ps2_stream import RING

RATE = 44100
MAX_SECONDS = 1800
COEFFICIENTS = ((0, 0), (60, 0), (115, -52), (98, -55), (122, -60))


def encode(pcm, *, reset_blocks=(), cancel=None, progress=None):
    """28 signed PCM samples -> one 16-byte SPU block, with closed-loop history.

    Choose a predictor using unquantized residuals, then quantize against the
    reconstructed history. Reset predictor zero at all explicit loop entries.
    """
    require(len(pcm) > 0, 'The audio file contains no samples.')
    blocks = (len(pcm)+27)//28
    resets = set(reset_blocks) | {0}
    result = bytearray(blocks*16)
    h1 = h2 = 0
    for block in range(blocks):
        if block % 1024 == 0:
            check_cancel(cancel)
            report(progress, 'Encoding PS2 audio (44,100 Hz mono)', block/blocks)
        values = list(pcm[block*28:block*28+28])
        values += [0]*(28-len(values))
        best, peak = 0, 1 << 30
        for predictor, (a, b) in enumerate(COEFFICIENTS[:1] if block in resets else COEFFICIENTS):
            p1, p2, maximum = h1, h2, 0
            for sample in values:
                residual = sample-((p1*a+p2*b+32) >> 6)
                maximum = max(maximum, abs(residual))
                p2, p1 = p1, sample
            if maximum < peak:
                best, peak = predictor, maximum
        shift = 12
        while shift and peak > 7*(4096 >> shift):
            shift -= 1
        step = 4096 >> shift
        a, b = COEFFICIENTS[best]
        offset = block*16
        result[offset] = (best << 4) | shift
        result[offset+1] = 2
        for index, sample in enumerate(values):
            predicted = (h1*a+h2*b+32) >> 6
            residual = sample-predicted
            value = max(-8, min(7, (residual+step//2)//step))
            h2, h1 = h1, max(-32768, min(32767, predicted+value*step))
            result[offset+2+index//2] |= (value & 15) << (4*(index % 2))
    check_cancel(cancel)
    return bytes(result)


def initial_ring(body, first, end):
    require(len(body) % 16 == 0 and 0 <= first <= end <= len(body)
            and first % 16 == end % 16 == 0 and end > 0, 'Invalid PS2 loop range.')
    data = bytearray(body[:min(RING, end)])
    while len(data) < RING:
        part = body[first:end] if first < end else bytes(min(RING-len(data), 16384))
        data += part[:RING-len(data)]
    data[1::16] = b'\x02'*(RING//16)
    data[1], data[-15] = 6, 3
    return bytes(data)


def prepare(path, folder, loop='whole', loop_start=None, loop_end=None, cancel=None, progress=None):
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink(), 'Choose a local audio or video file.')
    identity = stamp(path.stat())
    ffmpeg, _ = bgm_audio.engines(cancel)
    output = Path(folder)/'decoded.wav'
    command = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-xerror', '-n',
        '-protocol_whitelist', 'file', '-format_whitelist',
        'wav,mp3,flac,mov,aac,ogg,aiff,asf,matroska,webm,avi', '-i', path,
        '-map', '0:a:0', '-vn', '-sn', '-dn', '-t', str(MAX_SECONDS+1),
        '-ac', '1', '-ar', str(RATE), '-c:a', 'pcm_s16le', '-f', 'wav', output]
    bgm_audio.run(command, output, (MAX_SECONDS+2)*RATE*2, 'Converting audio for PS2', cancel, progress)
    require(stamp(path.stat()) == identity, 'The input audio changed during conversion.')
    with wave.open(str(output), 'rb') as reader:
        require(reader.getnchannels() == 1 and reader.getsampwidth() == 2 and reader.getframerate() == RATE
                and 0 < reader.getnframes() <= MAX_SECONDS*RATE, 'Choose nonempty audio up to 30 minutes long.')
        raw = reader.readframes(reader.getnframes())
    require(0 < len(raw) <= MAX_SECONDS*RATE*2 and len(raw) % 2 == 0,
            'Choose nonempty audio up to 30 minutes long.')
    pcm = array('h'); pcm.frombytes(raw)
    if sys.byteorder != 'little':
        pcm.byteswap()
    frames = (len(pcm)+27)//28
    require(loop in ('whole', 'none', 'keep', 'custom'), 'Unknown PS2 loop mode.')
    first, end = 0, frames*16
    if loop in ('none', 'keep'):
        first = end  # PS2 conversions do not inherit container-specific loops.
    elif loop == 'custom':
        require(type(loop_start) is int and type(loop_end) is int
                and 0 <= loop_start < loop_end <= len(pcm), 'The custom loop is outside the decoded audio.')
        first, end = loop_start//28*16, (loop_end+27)//28*16
    body = encode(pcm, reset_blocks=(first//16,), cancel=cancel, progress=progress)
    return body, initial_ring(body, first, end), first, end, len(pcm)
