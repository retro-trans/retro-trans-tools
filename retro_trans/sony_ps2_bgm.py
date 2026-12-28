"""Construct original SCEI sequence/bank metadata for sampled PS2 music.

No game sequence, instrument bank or audio bytes are embedded here.
"""
import struct


def _chunk(tag, body):
    size = (12 + len(body) + 15) & ~15
    return b'IECS' + tag + struct.pack('<I', size) + body + b'\xff' * (size-12-len(body))


def _indexed(tag, records):
    position = 16 + 4*len(records)
    offsets = []
    for record in records:
        offsets.append(position)
        position += len(record)
    return _chunk(tag, struct.pack('<I', len(records)-1)
                  + struct.pack('<'+'I'*len(offsets), *offsets) + b''.join(records))


def bank(body_size, rate=44100, *, loop_channel=15):
    """One held note and a looping mono sample; driver supplies the ring data."""
    version = _chunk(b'sreV', struct.pack('<I', 0x20000))
    # Keep one note held with a native endless controller loop, avoiding
    # reliance on a very large tick counter. The game can still stop/fade it.
    # EZMIDI uses channel 15 NRPN selection followed by Data Entry to
    # commit loop markers. Merely writing controller 99 does not loop.
    if loop_channel not in (0, 15):
        raise ValueError('Unsupported native MIDI loop channel')
    events = bytes.fromhex('00ff510307a12000c000')
    if loop_channel == 0:
        events += bytes.fromhex('01b0077f010a40010b7f')
    events += bytes.fromhex('00903c7f00')
    events += bytes((0xb0 | loop_channel, 99, 0, 5 if loop_channel == 0 else 0, 6, 0))
    # MX's MODMIDI uses channel 0 and separate controller ticks; Z's EZMIDI
    # uses channel 15. Both keep the held note outside the repeated region.
    events += bytes.fromhex('cb00630105060005260000ff2f00') if loop_channel == 0 else bytes.fromhex('cb00630100060000260000ff2f00')
    midi = _indexed(b'idiM', [struct.pack('<IH', 6, 480)+events])
    song = _indexed(b'gnoS', [struct.pack('<8B', 160, 0, 0, 160, 127, 127, 0, 0)])
    seq = version + _chunk(b'uqeS', struct.pack('<5I', 48+len(midi)+len(song),
                            48+len(midi), 48, 0xffffffff, 0xffffffff)) + midi + song
    vagi = _indexed(b'igaV', [struct.pack('<IHBB', 0, rate, 1, 255)])
    sample = bytearray(42)
    sample[2], sample[4], sample[11] = 1, 127, 60
    sample[13], sample[15], sample[16], sample[17] = 64, 10, 127, 255
    struct.pack_into('<HH', sample, 18, 0x000f, 0)
    for offset in (6, 9, 23, 25, 27, 29, 31):
        sample[offset] = 60
    sample[41] = 3
    samples = _indexed(b'lpmS', [sample])
    sets = _indexed(b'tesS', [struct.pack('<4BH', 2, 1, 127, 1, 0)])
    program = bytearray(36)
    struct.pack_into('<I4B', program, 0, 36, 1, 20, 127, 64)
    program[11], program[13] = 60, 255
    struct.pack_into('<2H4h', program, 20, 100, 100, 128, 128, 128, 128)
    split = bytearray(20)
    split[2], split[4], split[11], split[13], split[15] = 0, 127, 60, 60, 60
    split[16], split[17] = 127, 64
    struct.pack_into('<HH', split, 6, 256, 256)
    programs = _indexed(b'gorP', [program+split])
    va = 80; sa = va+len(vagi); ss = sa+len(samples); pr = ss+len(sets)
    hd = version + _chunk(b'daeH', struct.pack('<6I7I', pr+len(programs), body_size,
                    pr, ss, sa, va, *([0xffffffff]*7))) + vagi+samples+sets+programs
    return seq, hd
