"""Reconstruct MX's hash-checked sound module using only local game bytes."""
import base64
import hashlib
import json
from pathlib import Path
import struct

from .mx_bgm import require
from .ps2_stream import RING

DRIVER_SHA256 = 'ee29370e123d1c71b34ed9690d095830c6b5b21048e0491fdcbea7bd075d121c'


def adapter():
    data = json.loads((Path(__file__).parent/'resources/mx-ps2-stream.json').read_text(encoding='utf-8'))
    require(data['schema_version'] == 1 and data['base'] == 0x84000
            and 0x84000 < data['memory'] < 0x100000, 'Invalid MX PS2 playback adapter.')
    return data


def install(original, config):
    require(hashlib.sha256(original).hexdigest() == DRIVER_SHA256,
            'Unsupported or already customized MX PS2 sound driver. Start from a clean ISO.')
    a = adapter()
    offset = struct.unpack_from('<I', original, 32)[0]
    count = struct.unpack_from('<H', original, 48)[0]
    require(count == 13 and offset+count*40 <= len(original), 'Unsupported MX sound module sections.')
    rows = [list(struct.unpack_from('<10I', original, offset+i*40)) for i in range(count)]
    flat = bytearray(a['memory'])
    flat[:78112] = original[160:160+78112]
    for address, encoded in a['segments']:
        data = base64.b64decode(encoded, validate=True)
        require(a['base'] <= address <= len(flat)-len(data), 'MX adapter section is out of bounds.')
        flat[address:address+len(data)] = data
    symbols, rel = a['symbols'], list(a['relocations'])
    require(flat[0x6bb8:0x6bc0] == bytes.fromhex('c8ffbd273400bfaf'), 'Unsupported MX PS2 playback hook.')
    struct.pack_into('<II', flat, 0x6bb8, 0x08000000 | (symbols['bg_transfer'] >> 2), 0)
    rel.append((symbols['original_transfer']+8, 4))
    require(len(config) == 86*32 and symbols['config']+len(config) <= len(flat), 'Invalid MX music configuration.')
    flat[symbols['config']:symbols['config']+len(config)] = config
    parts = [original[r[4]:r[4]+r[5]] if r[1] != 8 else b'' for r in rows]
    parts[3] += struct.pack('<II', 0x6bb8, 4)
    parts[7] += b''.join(struct.pack('<II', *r) for r in rel)
    rows[6][5] = len(flat)-rows[6][3]
    rows[8][3], rows[8][5] = len(flat), 0
    out = bytearray(original[:160])+flat
    for index, row in enumerate(rows):
        if index == 0:
            continue
        if index in (1, 2, 4, 6):
            if index == 6:
                row[4] = 160+row[3]
            continue
        if row[1] == 8:
            row[4] = 160+len(flat)
            continue
        out += bytes((-len(out)) % max(row[8], 1))
        row[4], row[5] = len(out), len(parts[index])
        out += parts[index]
    out += bytes((-len(out)) % 4)
    struct.pack_into('<I', out, 32, len(out))
    out += b''.join(struct.pack('<10I', *row) for row in rows)
    struct.pack_into('<II', out, 100, len(flat), len(flat))
    struct.pack_into('<II', out, 132, len(flat)-71456, 0)
    return bytes(out)
