"""Dispatch music tools; each backend validates the actual disc and game ID."""
from pathlib import Path
from . import mx_bgm, srw_z_bgm


def inspect(path, cancel=None, progress=None):
    with Path(path).open('rb') as stream:
        stream.seek(16*2048+8)
        ps2 = stream.read(32).rstrip(b' \0') == b'PLAYSTATION'
    return (srw_z_bgm if ps2 else mx_bgm).inspect(path, cancel, progress)


def backend(image):
    return srw_z_bgm if isinstance(image, srw_z_bgm.Image) else mx_bgm
