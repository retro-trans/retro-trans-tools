"""Reproduce tiny synthetic tones. Development FFmpeg with encoders required."""
from pathlib import Path
import math
import struct
import subprocess
import wave

ROOT = Path(__file__).resolve().parent
with wave.open(str(ROOT/'tone.wav'), 'wb') as stream:
    stream.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
    stream.writeframes(b''.join(struct.pack('<h', round(6000*math.sin(2*math.pi*733*i/48000))) for i in range(3840)))
for extension, codec in [('mp3', 'libmp3lame'), ('flac', 'flac'), ('m4a', 'aac'), ('aac', 'aac'),
                         ('ogg', 'libvorbis'), ('opus', 'libopus'), ('aiff', 'pcm_s16be'),
                         ('wma', 'wmav2'), ('mp4', 'aac'), ('mkv', 'flac'), ('webm', 'libopus'),
                         ('avi', 'pcm_s16le')]:
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(ROOT/'tone.wav'), '-map_metadata', '-1',
                    '-c:a', codec, str(ROOT/('tone.'+extension))], check=True)
# A real video stream verifies that only audio is decoded, even though the
# minimal runtime intentionally does not contain video decoders.
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=32x32:r=25',
                '-i', str(ROOT/'tone.wav'), '-map', '0:v:0', '-map', '1:a:0', '-t', '0.08',
                '-c:v', 'mpeg4', '-c:a', 'aac', '-map_metadata', '-1', str(ROOT/'tone.mp4')], check=True)
