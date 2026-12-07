"""Build and validate standard game releases. Game binaries never leave disk.

python -m retro_trans.release build config.json --out release-directory
python -m retro_trans.release validate release-directory
"""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from .core import PatchError, safe_name, sha256_file, engine_context, encode, decode, check_cancel
from .catalog import validate_manifest, atomic_json


def verification_names(manifest):
    if 'verification_assets' not in manifest:
        return 'SHA256SUMS.txt', 'VALIDATION.json'
    if manifest.get('schema_version') == 2 and manifest['verification_assets'] == 'automatic':
        return 'AUTOMATIC-SHA256SUMS.txt', 'AUTOMATIC-VALIDATION.json'
    raise PatchError('Unsupported release verification asset names.')


def build_release(config_path, output, cancel=None, progress=None, cache=None, library=None):
    """Prepare explicit combined sources privately, then use the ordinary builder."""
    from .combined import concatenate
    config_path = Path(config_path).resolve()
    config = json.loads(config_path.read_text(encoding='utf-8'))
    if not any('source_files' in row for row in config.get('patches', [])):
        return _build_release(config_path, output, cancel, progress, cache, library)
    # Registration and output checks happen before reading original game files.
    from .game_library import validate_registration
    validate_registration(config, library=library)
    output = Path(output).absolute()
    if output.exists():
        raise PatchError('Release directory already exists. Use a new directory.')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.release-source-', dir=str(output.parent)) as temporary:
        originals = []
        for index, row in enumerate(config['patches']):
            if 'source_files' not in row:
                continue
            if 'source' in row or 'combined_source' in row:
                raise PatchError('Use source_files instead of source for a combined input.')
            files = row.pop('source_files')
            if not isinstance(files, list) or not 2 <= len(files) <= 16:
                raise PatchError('A combined source requires two to sixteen files.')
            unresolved = [config_path.parent / item['source'] for item in files]
            paths = [p.resolve() for p in unresolved]
            if any(not p.is_file() or p.is_symlink() for p in unresolved) or len(set(paths)) != len(paths):
                raise PatchError('Combined inputs must be distinct regular files.')
            if shutil.disk_usage(output.parent).free < sum(p.stat().st_size for p in paths) + 64 * 1024**2:
                raise PatchError('Not enough space to prepare the combined release source.')
            metadata = [dict(name=item['name'], bytes=p.stat().st_size, sha256=sha256_file(p, cancel, progress))
                        for item, p in zip(files, paths)]
            row['combined_source'] = dict(method='concat', files=metadata)
            from .combined import components
            parts = components(row['combined_source'])
            source = Path(temporary) / ('source-' + str(index) + '.bin')
            concatenate(paths, parts, source, cancel, progress)
            row['source'] = str(source)
            originals.extend(zip(paths, parts))
        return _build_release(config_path, output, cancel, progress, cache, library, config, originals)


def _build_release(config_path, output, cancel=None, progress=None, cache=None, library=None, config=None, originals=()):
    config_path = Path(config_path).resolve()
    config = config if config is not None else json.loads(config_path.read_text(encoding="utf-8"))
    output = Path(output).absolute()
    if output.exists():
        raise PatchError("Release directory already exists. Use a new directory; published versions are immutable.")
    from .game_library import validate_registration
    validate_registration(config, library=library)
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = {k: config[k] for k in ("game_id", "game_name", "platform", "version", "source_commit")}
    manifest.update(schema_version=2 if 'solutions' in config else 1, patches=[])
    if any('combined_source' in row for row in config['patches']):
        manifest.update(schema_version=3, min_app_version='0.5.23')
    if 'verification_assets' in config:
        manifest['verification_assets'] = config['verification_assets']
    sums_name, validation_name = verification_names(manifest)
    manifest['package_ids'] = copy.deepcopy(config['package_ids'])
    inputs = []
    digests = {}
    names = set()
    # Validate all config paths and names before any expensive encoding.
    for row in config["patches"]:
        name = safe_name(row["patch"])
        if not name.lower().endswith(".xdelta") or name.casefold() in names:
            raise PatchError("Each patch needs a unique .xdelta filename.")
        names.add(name.casefold())
        source = (config_path.parent / row["source"]).resolve()
        target = (config_path.parent / row["target"]).resolve()
        if not source.is_file() or not target.is_file():
            raise PatchError("A configured source or target file does not exist.")
        for path in (source, target):
            if path not in digests:
                digests[path] = (sha256_file(path, cancel, progress), path.stat().st_size)
        entry = {k: row[k] for k in ("patch", "edition", "language", "source_version", "source_format", "target_format")}
        entry.update({k: row[k] for k in ("platform", "game_name") if k in row})
        if 'combined_source' in row:
            entry['combined_source'] = copy.deepcopy(row['combined_source'])
        entry.update(source_sha256=digests[source][0], source_bytes=digests[source][1],
                     target_sha256=digests[target][0], target_bytes=digests[target][1],
                     patch_sha256="0" * 64, patch_bytes=0)
        manifest["patches"].append(entry)
        inputs.append((source, target))
    unchanged = []
    if 'solutions' in config:
        manifest['solutions'] = copy.deepcopy(config['solutions'])
        for solution in manifest['solutions']:
            if any('directory' in item for item in solution['files'] + solution.get('copy_files', [])):
                from .solutions import DIRECTORY_MIN_VERSION
                manifest['min_app_version'] = DIRECTORY_MIN_VERSION
            for item in solution.get('copy_files', []):
                source = (config_path.parent / item.pop('source')).resolve()
                if not source.is_file():
                    raise PatchError('A configured unchanged file does not exist.')
                if source not in digests:
                    digests[source] = (sha256_file(source, cancel, progress), source.stat().st_size)
                item['sha256'], item['bytes'] = digests[source]
                unchanged.append((source, item['sha256'], item['bytes']))
    validate_manifest(manifest)
    largest = max(p["target_bytes"] for p in manifest["patches"])
    if shutil.disk_usage(output.parent).free < largest * 2 + 64 * 1024 * 1024:
        raise PatchError("Not enough space to encode and verify this release.")
    with tempfile.TemporaryDirectory(prefix=".release-build-", dir=str(output.parent)) as temporary:
        stage = Path(temporary)
        with engine_context(cache=cache, cancel=cancel, progress=progress) as engine:
            for row, entry, (source, target) in zip(config['patches'], manifest["patches"], inputs):
                delta = stage / entry["patch"]
                if 'patch_source' in row:
                    # Import an issued delta byte for byte, with a new full decode proof.
                    shutil.copyfile((config_path.parent / row['patch_source']).resolve(), delta)
                else:
                    encode(engine, source, target, delta, cancel, progress)
                decoded = stage / "verification.part"
                decode(engine, source, delta, decoded, entry["target_bytes"], cancel, progress)
                if decoded.stat().st_size != entry["target_bytes"] or sha256_file(decoded, cancel, progress) != entry["target_sha256"]:
                    raise PatchError("Patch round-trip verification failed: " + entry["patch"])
                # Check inputs again in case either changed during encoding.
                if sha256_file(source, cancel) != entry["source_sha256"] or sha256_file(target, cancel) != entry["target_sha256"]:
                    raise PatchError("A release input changed during the build.")
                decoded.unlink()
                entry["patch_sha256"] = sha256_file(delta, cancel)
                entry["patch_bytes"] = delta.stat().st_size
        for source, digest, size in unchanged:
            if source.stat().st_size != size or sha256_file(source, cancel) != digest:
                raise PatchError('An unchanged solution file changed during the build.')
        atomic_json(stage / "BUILD-MANIFEST.json", manifest)
        atomic_json(stage / validation_name, {"schema_version": 1, "manifest_sha256": sha256_file(stage / "BUILD-MANIFEST.json"),
            "patches": [{"patch": p["patch"], "roundtrip_verified": True, "target_sha256": p["target_sha256"]} for p in manifest["patches"]]})
        checksums = ["{}  {}".format(sha256_file(p), p.name) for p in sorted(stage.iterdir())]
        (stage / sums_name).write_text("\n".join(checksums) + "\n", encoding="utf-8")
        validate_directory(stage)
        check_cancel(cancel)
        for path, (name, size, digest) in originals:
            if path.stat().st_size != size or sha256_file(path, cancel) != digest:
                raise PatchError('A combined-source input changed during the build: ' + name)
        # Reserve the final directory exclusively; never merge/overwrite builds.
        output.mkdir()
        try:
            for path in stage.iterdir():
                os.rename(path, output / path.name)
        except BaseException:
            shutil.rmtree(output)
            raise
    return manifest


def validate_directory(directory):
    directory = Path(directory)
    manifests = list(directory.glob("BUILD-MANIFEST*.json"))
    if len(manifests) != 1 or manifests[0].name != "BUILD-MANIFEST.json":
        raise PatchError("Release requires exactly one BUILD-MANIFEST.json.")
    manifest = validate_manifest(json.loads(manifests[0].read_text(encoding="utf-8")))
    sums_name, validation_name = verification_names(manifest)
    expected = {p["patch"] for p in manifest["patches"]}
    present = {p.name for p in directory.iterdir() if p.suffix.lower() in (".xdelta", ".vcdiff")}
    if expected != present:
        raise PatchError("Release patch assets do not exactly match the manifest.")
    for p in manifest["patches"]:
        path = directory / p["patch"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size != p["patch_bytes"] or sha256_file(path) != p["patch_sha256"].lower():
            raise PatchError("Patch integrity check failed: " + p["patch"])
    sums_path = directory / sums_name
    checksums = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        parts = line.split("  ", 1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise PatchError('Invalid ' + sums_name + '.')
        name = safe_name(parts[1])
        if name in checksums:
            raise PatchError("Duplicate checksum entry.")
        checksums[name] = parts[0]
        path = directory / name
        if not path.is_file() or path.is_symlink() or sha256_file(path) != parts[0]:
            raise PatchError("Release checksum failed: " + name)
    if not (expected | {"BUILD-MANIFEST.json", validation_name}) <= checksums.keys():
        raise PatchError("Missing required release checksums.")
    validation = json.loads((directory / validation_name).read_text(encoding="utf-8"))
    rows = validation.get("patches", [])
    if validation.get("manifest_sha256") != sha256_file(manifests[0]) or len(rows) != len(expected):
        raise PatchError("Validation report does not match this manifest.")
    reported = {p.get("patch"): p for p in rows}
    for p in manifest["patches"]:
        row = reported.get(p["patch"], {})
        if row.get("roundtrip_verified") is not True or row.get("target_sha256") != p["target_sha256"]:
            raise PatchError("Missing successful round-trip report: " + p["patch"])
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("config")
    build.add_argument("--out", required=True)
    build.add_argument('--library', help='Reviewed game-library.json containing this game and every platform ID.')
    validate = sub.add_parser("validate")
    validate.add_argument("directory")
    validate.add_argument('--for-publication', action='store_true', help='Require central package-ID registration for a new release.')
    validate.add_argument('--library')
    validate.add_argument('--repo')
    args = parser.parse_args()
    try:
        if args.command == "build":
            from .game_library import read
            build_release(args.config, args.out, library=read(args.library) if args.library else None)
            print("Verified release built:", args.out)
        else:
            manifest = validate_directory(args.directory)
            if args.for_publication:
                from .game_library import read, validate_registration
                validate_registration(manifest, args.repo, read(args.library) if args.library else None)
            print("Release manifest, checksums, and validation report agree.")
    except (PatchError, OSError, ValueError, KeyError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
