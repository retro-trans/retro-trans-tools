"""Bounded local reconstruction of SRW Z's version-checked sound module."""
import base64
import json
from pathlib import Path
import struct

from .mx_bgm import require

RING = 0xe0000


def varint(value):
    require(0 <= value <= 0x7fffffff, 'Invalid module integer.')
    parts = [value & 127]
    while value >> 7:
        value >>= 7
        parts.append(value & 127)
    result = bytearray(x << 1 for x in reversed(parts))
    result[-1] |= 1
    return bytes(result)


def unpack(data):
    """Strict Banpresto LZ: no truncated literals or clamped overruns."""
    position = 0

    def byte():
        nonlocal position
        require(position < len(data), 'Truncated PS2 module.')
        value = data[position]; position += 1
        return value

    def integer(seed=0):
        value = seed
        for _ in range(5):
            value = (value << 7) | byte()
            require(value <= 0xffffffff, 'Invalid compressed-module integer.')
            if value & 1:
                return value >> 1
        require(False, 'Invalid compressed-module integer.')

    size, flags = integer(), integer()
    require(96 <= size <= 2*1024*1024, 'Unsupported decompressed PS2 module size.')
    if not ((1 << (((flags >> 1) & 15)+8)) >= size and flags & 0x21 == 1) and flags & 0x40:
        integer()
    integer()
    out = bytearray()
    while len(out) < size:
        token = byte()
        literals = token & 15 or integer()
        references = token >> 4 or integer()
        require(0 < literals <= size-len(out) and position+literals <= len(data),
                'Invalid PS2 module literal length.')
        out += data[position:position+literals]; position += literals
        if len(out) == size:
            break
        require(0 < references <= size-len(out), 'Invalid PS2 module reference count.')
        for _ in range(references):
            token = byte(); distance = token & 15
            distance = distance >> 1 if distance & 1 else integer(distance)
            length = (token >> 4 or integer())+1
            require(distance < len(out) and length <= size-len(out), 'Invalid PS2 module back-reference.')
            for _ in range(length):
                out.append(out[-distance-1])
            if len(out) == size:
                break
    require(position == len(data) or not any(data[position:]), 'Unexpected trailing PS2 module data.')
    return bytes(out)


def pack(data):
    # A bounded, literal-only record. Larger than LZ, but cannot overrun the
    # game's decompressor. The EE allocation and ISO extents grow together.
    result = varint(len(data))+varint(1)+varint(0)+b'\x10'+varint(len(data))+data
    require(unpack(result) == data, 'PS2 module compression verification failed.')
    return result


def adapter():
    path = Path(__file__).parent/'resources/srw-z-stream.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    require(data['schema_version'] == 1 and data['base'] == 0x3000
            and 0x3000 < data['memory'] < 128*1024, 'Invalid SRW Z playback adapter.')
    return data


def install_irx(original, config):
    a = adapter()
    require(original[:7] == b'\x7fELF\x01\x01\x01' and len(original) >= 160,
            'Invalid SRW Z sound module.')
    offset = struct.unpack_from('<I', original, 32)[0]
    count = struct.unpack_from('<H', original, 48)[0]
    require(count == 11 and offset+count*40 <= len(original), 'Unsupported sound module sections.')
    rows = [list(struct.unpack_from('<10I', original, offset+i*40)) for i in range(count)]
    flat = bytearray(a['memory'])
    flat[:5264] = original[160:160+5264]
    for address, encoded in a['segments']:
        data = base64.b64decode(encoded, validate=True)
        require(0x3000 <= address <= len(flat)-len(data), 'Adapter section is out of bounds.')
        flat[address:address+len(data)] = data
    rel = list(a['relocations'])
    symbols = a['symbols']
    for address, expected, entry, trampoline in (
            (0x9c8, 'b8ffbd273c00bfaf', 'bg_transfer', 'original_transfer'),
            (0xd10, 'e8ffbd2721108000', 'bg_memory', 'original_memory')):
        require(flat[address:address+8] == bytes.fromhex(expected), 'Unsupported SRW Z playback code.')
        struct.pack_into('<II', flat, address, 0x08000000 | (symbols[entry] >> 2), 0)
        rel.extend(((address, 4), (symbols[trampoline]+8, 4)))
    require(len(config) == 102*32 and symbols['config']+len(config) <= len(flat), 'Invalid music configuration.')
    flat[symbols['config']:symbols['config']+len(config)] = config
    parts = [original[r[4]:r[4]+r[5]] if r[1] != 8 else b'' for r in rows]
    rows[4][5] = len(flat); rows[6][5] = rows[8][5] = 0
    parts[5] += parts[7]+b''.join(struct.pack('<II', address, kind) for address, kind in rel)
    parts[7] = b''
    out = bytearray(original[:160])+flat
    for index, row in enumerate(rows):
        if index in (0, 10):
            continue
        if index in (4, 6, 8):
            row[4] = 160+row[3]
            continue
        out += bytes((-len(out)) % max(row[8], 16))
        row[4], row[5] = len(out), len(parts[index])
        out += parts[index]
    out += bytes((-len(out)) % 4)
    struct.pack_into('<I', out, 32, len(out))
    out += b''.join(struct.pack('<10I', *row) for row in rows)
    struct.pack_into('<II', out, 100, len(flat), len(flat))
    struct.pack_into('<III', out, 128, len(flat), 0, 0)
    return bytes(out)


def rebuild(packed, config):
    raw = unpack(packed)
    require(len(raw) == 403360 and raw[:8] == struct.pack('<II', 16, 32), 'Unsupported SRW Z module container.')
    offsets = struct.unpack_from('<13I', raw, 32)
    require(offsets[0] == 0 and offsets[-1]+96 == len(raw)
            and all(a < b and a % 16 == 0 for a, b in zip(offsets, offsets[1:])), 'Invalid module offsets.')
    header, body = bytearray(raw[:96]), bytearray()
    for index, (a, b) in enumerate(zip(offsets, offsets[1:])):
        module = raw[96+a:96+b]
        if index == 10:
            module = install_irx(module, config)
        struct.pack_into('<I', header, 32+index*4, len(body))
        body += module; body += bytes((-len(body)) % 16)
    struct.pack_into('<I', header, 80, len(body))
    updated = bytes(header+body)
    return pack(updated), len(updated)
