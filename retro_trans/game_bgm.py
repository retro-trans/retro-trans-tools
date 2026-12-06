"""Dispatch music tools; each backend validates the actual disc and game ID."""
from pathlib import Path
import os
import re
from . import mx_bgm, mx_ps2_bgm, srw_z_bgm, z2_bgm
from .core import PatchError, check_cancel


def ps2_boot_id(stream, pvd, cancel=None):
    """Read only the bounded root directory and SYSTEM.CNF for dispatch.

    Game backends still validate the complete layout and playback hooks. Do
    not apply Z-specific padding rules before we know which game this is.
    """
    require, both = mx_bgm.require, mx_bgm.Iso.both
    require(pvd[:7] == b'\x01CD001\x01' and both(pvd, 128, 2) == 2048,
            'Choose a plain 2048-byte-sector ISO.')
    limit = both(pvd, 80, 4)*2048
    require(18*2048 <= limit <= os.fstat(stream.fileno()).st_size, 'Invalid ISO volume extent.')

    def read(offset, size, maximum):
        check_cancel(cancel)
        require(18*2048 <= offset <= limit and 0 < size <= min(maximum, limit-offset),
                'Invalid ISO identification extent.')
        stream.seek(offset)
        data = stream.read(size)
        require(len(data) == size, 'The ISO is truncated.')
        return data

    root = pvd[156:190]
    require(len(root) == 34 and root[0] == 34 and root[25] & 2, 'Invalid ISO root directory.')
    directory = read(both(root, 2, 4)*2048, both(root, 10, 4), 8*1024*1024)
    entries, pos = [], 0
    while pos < len(directory):
        check_cancel(cancel)
        length = directory[pos]
        if not length:
            pos = mx_bgm.rounded(pos+1)
            continue
        require(length >= 34 and pos+length <= len(directory) and pos % 2048+length <= 2048,
                'Invalid ISO root directory entry.')
        row = directory[pos:pos+length]
        require(33+row[32] <= length, 'Invalid ISO root filename.')
        if row[33:33+row[32]].upper() == b'SYSTEM.CNF;1':
            require(row[1] == 0 and row[25] == 0 and row[26:28] == b'\0\0',
                    'Unsupported PS2 boot configuration allocation.')
            entries.append((both(row, 2, 4)*2048, both(row, 10, 4)))
        pos += length
    require(len(entries) == 1, 'Missing or ambiguous PS2 SYSTEM.CNF.')
    cnf = read(*entries[0], 4096)
    boot = re.findall(rb'(?im)^BOOT2\s*=\s*cdrom0:\\([A-Z]{4}_\d{3}\.\d{2});1\s*$', cnf)
    require(len(boot) == 1, 'Unrecognized PS2 boot configuration.')
    return boot[0].decode('ascii').upper()


def inspect(path, cancel=None, progress=None):
    check_cancel(cancel)
    with Path(path).open('rb') as stream:
        stream.seek(16*2048)
        pvd = stream.read(2048)
        ps2 = pvd[8:40].rstrip(b' \0') == b'PLAYSTATION'
        if ps2:
            game_id = ps2_boot_id(stream, pvd, cancel)
            if game_id == 'SLPS_253.45':
                return mx_ps2_bgm.inspect(path, cancel, progress)
            if game_id not in srw_z_bgm.IDS:
                raise PatchError('Music replacement is not supported for this PS2 game ('+game_id+'). '
                                 'This build supports MX Portable (PSP), MX (PS2) and SRW Z (PS2).')
        else:
            iso = mx_bgm.Iso(stream, cancel)
            disc_id = mx_bgm.sfo_text(iso.file('/PSP_GAME/PARAM.SFO', 1024*1024)).get('DISC_ID')
            if disc_id in z2_bgm.PROFILES:
                return z2_bgm.inspect(path, cancel, progress)
    return (srw_z_bgm if ps2 else mx_bgm).inspect(path, cancel, progress)


def backend(image):
    if isinstance(image, z2_bgm.Image):
        return z2_bgm
    if isinstance(image, mx_ps2_bgm.Image):
        return mx_ps2_bgm
    return srw_z_bgm if isinstance(image, srw_z_bgm.Image) else mx_bgm
