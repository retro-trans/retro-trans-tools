"""Package only our linked MIPS adapter, never any bytes from a game module.

See native/srw_z_bgm/README.md for the compiler/linker invocation.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import struct


def package(source, destination, profile='srw_z'):
    assert profile in ('srw_z', 'mx_ps2')
    base = 0x3000 if profile == 'srw_z' else 0x84000
    data = Path(source).read_bytes()
    assert data[:7] == b'\x7fELF\x01\x01\x01'
    offset = struct.unpack_from('<I', data, 32)[0]
    count = struct.unpack_from('<H', data, 48)[0]
    rows = [struct.unpack_from('<10I', data, offset+i*40) for i in range(count)]
    symbols, relocations, segments = {}, [], []
    for row in rows:
        if row[2] & 2:
            assert row[3] >= base
            if row[1] != 8:
                raw = data[row[4]:row[4]+row[5]]
                segments.append([row[3], base64.b64encode(raw).decode()])
        if row[1] == 9 and rows[row[7]][2] & 2:
            for at in range(row[4], row[4]+row[5], 8):
                address, info = struct.unpack_from('<II', data, at)
                assert info & 255 in (2, 4, 5, 6)
                relocations.append([address, info & 255])
        if row[1] == 2:
            strings = rows[row[6]]
            for at in range(row[4], row[4]+row[5], 16):
                name, address, size, *_ = struct.unpack_from('<IIIBBH', data, at)
                start = strings[4]+name
                name = data[start:data.index(0, start)].decode()
                if name in ('bg_transfer', 'bg_memory', 'original_transfer', 'original_memory', 'config', 'state'):
                    symbols[name] = address
    result = dict(schema_version=1, base=base,
        memory=max(row[3]+row[5] for row in rows if row[2] & 2),
        symbols=symbols, segments=segments, relocations=relocations,
        source_sha256=hashlib.sha256(Path('native/'+profile+'_bgm/stream.c').read_bytes().replace(b'\r\n', b'\n')).hexdigest())
    Path(destination).write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('elf'); parser.add_argument('output')
    parser.add_argument('--profile', choices=('srw_z', 'mx_ps2'), default='srw_z')
    args = parser.parse_args()
    package(args.elf, args.output, args.profile)
