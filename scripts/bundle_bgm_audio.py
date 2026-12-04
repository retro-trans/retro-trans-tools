"""Build pinned offline MX audio tools and bundle their corresponding source.

Windows: Python, Git Bash, CMake, MSVC C++ and MinGW-w64 (gcc/mingw32-make).
Linux/macOS: Python, Git, CMake, a C++ compiler, make, libsndfile development files.
Never publishes. Run before packaging a desktop app with audio conversion.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ATRAC = 'cb170709f836cb43dc0312455188c791159d81dc'
FFMPEG = 'b591b1fc0f69af869a2462963b96ef8aeeb456b6'  # n8.1.4
CONFIGURE = ['--disable-autodetect', '--disable-iconv', '--disable-network', '--disable-x86asm',
    '--disable-everything', '--disable-programs', '--enable-ffmpeg', '--disable-doc',
    '--disable-debug', '--enable-small', '--disable-shared', '--enable-static',
    '--enable-protocol=file', '--enable-demuxer=wav,mp3,flac,mov,aac,ogg,aiff,asf,matroska,avi',
    '--enable-decoder=pcm_s16le,pcm_s24le,pcm_s32le,pcm_f32le,pcm_f64le,pcm_u8,pcm_s16be,'
    'pcm_s24be,pcm_s32be,pcm_f32be,pcm_f64be,mp3,mp3float,flac,aac,alac,vorbis,opus,wmav1,wmav2,atrac3',
    '--enable-parser=mpegaudio,aac,aac_latm,flac,vorbis,opus',
    '--enable-filter=aresample,aformat,anull', '--enable-encoder=pcm_s16le', '--enable-muxer=wav']


def run(command, cwd=None):
    subprocess.run(list(map(str, command)), cwd=cwd or ROOT, check=True)


def source(folder, url, revision):
    if not folder.exists():
        run(['git', 'clone', url, folder])
    if subprocess.check_output(['git', '-C', str(folder), 'diff', 'HEAD']).strip():
        raise ValueError('Source checkout has modifications: '+str(folder))
    run(['git', '-C', folder, 'checkout', '--detach', revision])
    run(['git', '-C', folder, 'submodule', 'update', '--init', '--recursive'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--generator', default='Visual Studio 16 2019')
    parser.add_argument('--bash', default='C:/Program Files/Git/bin/bash.exe' if os.name == 'nt' else 'bash')
    parser.add_argument('--mingw', default='C:/mingw64/bin')
    parser.add_argument('--use-built', action='store_true', help='Package already built, pinned sources (local development).')
    args = parser.parse_args()
    work = ROOT/'.build-tools'
    work.mkdir(exist_ok=True)
    atrac, ffmpeg = work/'atracdenc-src', work/'ffmpeg-src'
    source(atrac, 'https://github.com/dcherednik/atracdenc.git', ATRAC)
    source(ffmpeg, 'https://github.com/FFmpeg/FFmpeg.git', FFMPEG)
    build = work/('atracdenc-vs2019' if os.name == 'nt' else 'atracdenc-native')
    config = list(CONFIGURE)
    if os.name == 'nt':
        config += ['--target-os=mingw32', '--arch=x86_64', '--cc=gcc', '--extra-ldflags=-static']
    if not args.use_built:
        command = ['cmake', '-S', atrac, '-B', build, '-DCMAKE_BUILD_TYPE=Release']
        if os.name == 'nt':
            command += ['-G', args.generator, '-A', 'x64', '-DATRACDENC_PCM_IO_BACKEND=mediafoundation',
                        '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded']
        cmake_source = atrac/'CMakeLists.txt'
        original_cmake = cmake_source.read_bytes()
        try:
            if platform.system() == 'Darwin':
                # Upstream forces a universal target, but Homebrew supplies
                # architecture-specific libsndfile. Build each release natively.
                old = b'set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64")'
                if original_cmake.count(old) != 1:
                    raise ValueError('Unexpected upstream Mac build configuration')
                cmake_source.write_bytes(original_cmake.replace(old,
                    b'set(CMAKE_OSX_ARCHITECTURES "'+platform.machine().encode('ascii')+b'")'))
            run(command)
            run(['cmake', '--build', build, '--config', 'Release', '--parallel', '4'])
        finally:
            cmake_source.write_bytes(original_cmake)
        env = os.environ.copy()
        if os.name == 'nt':
            env['PATH'] = args.mingw+os.pathsep+str(Path(args.bash).parent)+os.pathsep+env['PATH']
        subprocess.run([args.bash, '-c', './configure '+shlex.join(config)], cwd=ffmpeg, env=env, check=True)
        subprocess.run([str(Path(args.mingw)/'mingw32-make.exe') if os.name == 'nt' else 'make', '-j4',
             'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg'], cwd=ffmpeg, env=env, check=True)
    machine = {'amd64': 'x86_64', 'aarch64': 'arm64'}.get(platform.machine().lower(), platform.machine().lower())
    target = ROOT/'retro_trans/resources/native/audio'/f'{platform.system().lower()}-{machine}'
    target.mkdir(parents=True, exist_ok=True)
    binaries = [build/'src/Release/atracdenc.exe', ffmpeg/'ffmpeg.exe'] if os.name == 'nt' else [build/'src/atracdenc', ffmpeg/'ffmpeg']
    hashes = {}
    for binary in binaries:
        shutil.copy2(binary, target/binary.name)
        hashes[binary.name] = hashlib.sha256(binary.read_bytes()).hexdigest()
    # Retain every tracked source, including submodules and their license texts.
    # No git metadata, user media, build outputs, credentials or machine paths.
    with zipfile.ZipFile(target/'corresponding-source.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, folder in [('atracdenc', atrac), ('ffmpeg', ffmpeg)]:
            files = subprocess.check_output(['git', '-C', str(folder), 'ls-files', '--recurse-submodules', '-z'])
            for path in files.decode('utf-8').split('\0'):
                if path and (folder/path).is_file():
                    archive.write(folder/path, name+'/'+path)
        archive.write(__file__, 'bundle_bgm_audio.py')
    for name, folder, filename in [('ATRACDENC', atrac, 'LICENSE'), ('FFMPEG', ffmpeg, 'COPYING.LGPLv2.1')]:
        shutil.copy2(folder/filename, target/(name+'-LICENSE.txt'))
    config_file = ffmpeg/'ffbuild/config.log'
    if config_file.is_file():
        # Only the configure command, not local compiler/environment diagnostics.
        configuration = subprocess.check_output([str(binaries[1]), '-version'], text=True)
    else:
        raise ValueError('FFmpeg build provenance is missing')
    (target/'NOTICE.txt').write_text(
        'Offline MX audio tools, invoked as separate programs.\n'
        'atracdenc: https://github.com/dcherednik/atracdenc/tree/'+ATRAC+' (LGPL-2.1-or-later).\n'
        'FFmpeg: https://github.com/FFmpeg/FFmpeg/tree/'+FFMPEG+' (LGPL-2.1-or-later).\n'
        'Unmodified corresponding source, dependency notices and build script: corresponding-source.zip.\n'
        'FFmpeg uses its built-in decoders only; networking and external codec libraries are disabled.\n'
        'Builds can be replaced/rebuilt with this script; bundled hashes detect missing/damaged tools.\n\n'+configuration,
        encoding='utf-8')
    manifest = dict(schema_version=1, sha256=hashes, atracdenc_commit=ATRAC, ffmpeg_commit=FFMPEG,
                    ffmpeg_configure=config)
    (target/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    print(target)


if __name__ == '__main__':
    main()
