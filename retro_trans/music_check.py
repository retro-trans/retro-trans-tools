"""Offline packaged music-engine check using generated audio only."""
import math
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import wave

from . import bgm_audio, mx_bgm, mx_ps2_stream, ps2_bgm_audio, ps2_stream, sony_ps2_bgm


def check():
    with tempfile.TemporaryDirectory(prefix='retro-music-check-') as temporary:
        root = Path(temporary)
        source = root/'tone.wav'
        with wave.open(str(source), 'wb') as dst:
            dst.setparams((1, 2, 44100, 0, 'NONE', 'not compressed'))
            dst.writeframes(b''.join(struct.pack('<h', round(4000*math.sin(i*2*math.pi*733/44100)))
                                     for i in range(4410)))
        psp = root/'psp'; psp.mkdir()
        track = SimpleNamespace(slot_bytes=65536, audio=SimpleNamespace(alignment=384))
        encoded = bgm_audio.convert(source, track, psp)
        data = encoded.read_bytes()
        info = mx_bgm.riff(lambda offset, size: data[offset:offset+size], 0, len(data))
        if info.samples != 4410:
            raise RuntimeError('Packaged ATRAC3 conversion lost samples')
        ps2 = root/'ps2'; ps2.mkdir()
        body, prefix, first, end, samples = ps2_bgm_audio.prepare(source, ps2)
        adapter = ps2_stream.adapter()
        mx_adapter = mx_ps2_stream.adapter()
        sequence, header = sony_ps2_bgm.bank(ps2_stream.RING)
        mx_sequence, mx_header = sony_ps2_bgm.bank(ps2_stream.RING, loop_channel=0)
        if samples != 4410 or not body or len(prefix) != ps2_stream.RING or not sequence or not header or not adapter or not mx_adapter or not mx_sequence or not mx_header:
            raise RuntimeError('Packaged PS2 conversion failed')
    return {'offline_conversion': True, 'atrac3': True, 'ps2_adpcm': True, 'srw_z_adapter': True, 'mx_ps2_adapter': True}
