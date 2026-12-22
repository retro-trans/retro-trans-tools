"""Versioned manifests, binary identities, deterministic routes and catalog I/O."""

from dataclasses import dataclass, field, replace
import hashlib
import heapq
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import urllib.parse

from .core import (Asset, GitHubClient, PatchError, Cancelled, CHUNK, check_cancel,
    report, safe_name, valid_hash, valid_size, validate_repo, cache_directory,
    engine_context, decode, output_path, publish_output)

APP_REPO = "retro-trans/retro-trans-tools"
CATALOG_URL = "https://raw.githubusercontent.com/retro-trans/retro-trans-tools/main/retro_trans/resources/catalog.json"
RESOURCE_DIR = Path(__file__).parent / "resources"


def version_key(value):
    if value == "original":
        return (-1,)
    if not isinstance(value, str) or not re.fullmatch(r"v?\d+(?:\.\d+){1,3}", value):
        raise PatchError("Stable versions must be numeric, for example 1.2.3.")
    parts = tuple(int(p) for p in value.lstrip("v").split("."))
    return parts + (0,) * (4 - len(parts))


def clean_version(value):
    version_key(value)
    return value.lstrip("v")


def text_field(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or any(ord(c) < 32 for c in value):
        raise PatchError("Invalid manifest field: " + name)
    return value


def validate_manifest(data, legacy=False):
    if not isinstance(data, dict):
        raise PatchError("Manifest must be a JSON object.")
    required = ("game_id", "game_name", "platform", "version", "patches")
    if any(k not in data for k in required):
        raise PatchError("Missing required release fields.")
    if not legacy and (type(data.get("schema_version")) is not int or data["schema_version"] not in (1, 2, 3)):
        raise PatchError("Unsupported manifest schema version.")
    for name in ("game_id", "game_name", "platform"):
        text_field(data[name], name)
    if 'package_ids' in data:
        from .game_library import package_ids
        package_ids(data['package_ids'])
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", data["game_id"]):
        raise PatchError("game_id must be a stable lowercase slug.")
    clean_version(data["version"])
    if data["version"] == "original":
        raise PatchError("A release must have a numeric target version.")
    if not legacy and not re.fullmatch(r"[a-fA-F0-9]{40}", str(data.get("source_commit", ""))):
        raise PatchError("source_commit must be the full 40-character Git commit.")
    patches = data["patches"]
    if not isinstance(patches, list) or not patches:
        raise PatchError("Manifest has no patches.")
    names = set()
    for p in patches:
        if not isinstance(p, dict):
            raise PatchError("Invalid patch record.")
        try:
            name = safe_name(p["patch"])
            if not name.lower().endswith((".xdelta", ".vcdiff")) or name.casefold() in names:
                raise PatchError("Patch asset names must be unique xdelta filenames.")
            names.add(name.casefold())
            for key in ("edition", "language", "source_format", "target_format"):
                text_field(p[key], key)
            for key in ("platform", "game_name"):
                if key in p:
                    text_field(p[key], key)
            for key in ("source_format", "target_format"):
                if not re.fullmatch(r"[a-z0-9]{1,12}", p[key]):
                    raise PatchError("Binary formats must be simple file extensions.")
            clean_version(p["source_version"])
            valid_hash(p["patch_sha256"])
            valid_size(p["patch_bytes"])
            for side in ("source", "target"):
                if p.get(side + "_bytes") is not None:
                    valid_size(p[side + "_bytes"])
                elif not legacy:
                    raise PatchError("Missing binary size: " + side)
                sha256, sha1 = p.get(side + "_sha256"), p.get(side + "_sha1")
                if sha256:
                    valid_hash(sha256)
                if sha1 and not re.fullmatch(r"[a-fA-F0-9]{40}", str(sha1)):
                    raise PatchError("Invalid legacy SHA-1.")
                if not sha256 and not (legacy and sha1):
                    raise PatchError("Missing binary SHA-256: " + side)
        except (KeyError, TypeError) as exc:
            raise PatchError("Incomplete patch metadata.") from exc
    from .solutions import validate_solutions
    validate_solutions(data, legacy)
    from .combined import validate as validate_combined
    validate_combined(data)
    return data


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=str(path.parent), suffix=".json.part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            json.dump(data, out, indent=2, ensure_ascii=False)
            out.write("\n")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@dataclass(frozen=True)
class FileIdentity:
    path: Path
    device: int
    inode: int
    size: int
    modified: int
    changed: int

    @classmethod
    def read(cls, path):
        path = Path(path).resolve(strict=True)
        info = path.stat()
        return cls(path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def check(self):
        if self != FileIdentity.read(self.path):
            raise PatchError("The selected source changed. Select it again.")


@dataclass(frozen=True)
class Identification:
    identity: FileIdentity
    hashes: tuple


@dataclass
class Binary:
    id: tuple
    game_name: str
    platform: str
    version: str
    edition: str
    language: str
    format: str
    size: object
    hashes: dict = field(default_factory=dict)
    source_parts: tuple = ()
    # Only a selection carries a completed hash check. Never attach it to
    # shared catalog nodes, which can match many different files.
    identified: Identification | None = field(default=None, compare=False, repr=False)

    @property
    def label(self):
        return "{} / {} / {} / {}".format(self.game_name, self.edition, self.language, self.version)


@dataclass(frozen=True)
class Edge:
    source: tuple
    target: tuple
    asset: Asset
    release_url: str


@dataclass(frozen=True)
class Plan:
    source: Binary
    target: Binary
    edges: tuple
    latest: Binary
    latest_reachable: bool = True

    @property
    def summary(self):
        versions = [self.source.version] + [e.target[-1] for e in self.edges]
        text = " → ".join(versions)
        if self.target.version != self.latest.version:
            text += "  (latest published: {})".format(self.latest.version)
            if not self.latest_reachable:
                text += " — no compatible route to that version from this file."
        return text


class Catalog:
    def __init__(self, data):
        if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1 or not isinstance(data.get("releases"), list):
            raise PatchError("Unsupported catalog format.")
        withdrawn = data.get("withdrawn_releases", [])
        if not isinstance(withdrawn, list):
            raise PatchError("Invalid withdrawn release records.")
        self.data, self.nodes, self.edges, self.withdrawn_edges = data, {}, [], []
        identities = {}
        seen_releases = set()
        for retired, release in [(False, r) for r in data["releases"]] + [(True, r) for r in withdrawn]:
            try:
                if retired:
                    text_field(release["reason"], "withdrawal reason")
                repo = validate_repo(release["repo"])
                tag = text_field(release["tag"], "tag")
                key = (retired, repo, tag)
                if key in seen_releases:
                    raise PatchError("Duplicate catalog release.")
                seen_releases.add(key)
                m = validate_manifest(release["manifest"], legacy=release.get("legacy") is True)
                if clean_version(tag) != clean_version(m["version"]):
                    raise PatchError("Release tag and manifest version disagree.")
                for p in m["patches"]:
                    source = self.add_binary(m, p, "source", clean_version(p["source_version"]))
                    target = self.add_binary(m, p, "target", clean_version(m["version"]))
                    url = release["assets"][p["patch"]]
                    expected = "https://github.com/{}/releases/download/{}/".format(repo, urllib.parse.quote(tag, safe=""))
                    if not isinstance(url, str) or not url.startswith(expected) or url[len(expected):] != urllib.parse.quote(p["patch"]):
                        raise PatchError("Patch URL does not match its release asset.")
                    asset = Asset(p["patch"], url, p["patch_bytes"], p["patch_sha256"].lower())
                    identity = (asset.size, asset.sha256)
                    if url in identities:
                        raise PatchError("A patch URL occurs more than once, or is both active and withdrawn.")
                    identities[url] = identity
                    (self.withdrawn_edges if retired else self.edges).append(
                        Edge(source.id, target.id, asset, "https://github.com/{}/releases/tag/{}".format(repo, tag)))
            except (KeyError, TypeError, AttributeError) as exc:
                raise PatchError("Incomplete catalog release.") from exc
        self.available_ids = {node for edge in self.edges for node in (edge.source, edge.target)}
        from .solutions import load_solutions
        load_solutions(self)
        from .dcp_automatic import load_records
        self.dcp_profiles = load_records(data.get('dcp_releases', []))

    def add_binary(self, manifest, patch, side, version):
        key = (manifest["game_id"], patch["edition"], patch["language"], version)
        platform = patch.get("platform", manifest["platform"])
        game_name = patch.get("game_name", manifest["game_name"])
        hashes = {algorithm: patch[side + "_" + algorithm].lower() for algorithm in ("sha256", "sha1") if patch.get(side + "_" + algorithm)}
        size = patch.get(side + "_bytes")
        from .combined import components
        parts = components(patch['combined_source']) if side == 'source' and 'combined_source' in patch else ()
        if key in self.nodes:
            node = self.nodes[key]
            if node.source_parts != parts:
                raise PatchError('Conflicting combined-source definition for binary ' + node.label)
            if node.platform != platform or node.format != patch[side + "_format"]:
                raise PatchError("Conflicting platform or format for binary " + node.label)
            if node.size is not None and size is not None and node.size != size:
                raise PatchError("Conflicting sizes for binary " + node.label)
            shared = node.hashes.keys() & hashes.keys()
            if not shared or any(node.hashes[a] != hashes[a] for a in shared):
                raise PatchError("Conflicting or unlinked hashes for binary " + node.label)
            node.hashes.update(hashes)
            if node.size is None:
                node.size = size
            return node
        node = Binary(key, game_name, platform, version,
            patch["edition"], patch["language"], patch[side + "_format"], size, hashes, parts)
        self.nodes[key] = node
        return node

    def versions(self, source):
        from .dcp_automatic import DcpSource, DcpVersion, versions
        if isinstance(source, DcpSource):
            return [DcpVersion(v) for v in versions(source)]
        from .solutions import SolutionSource, solution_versions
        if isinstance(source, SolutionSource):
            return solution_versions(self, source)
        published = {e.target for e in self.edges}
        return sorted((n for n in self.nodes.values() if n.id in published and n.id[:3] == source.id[:3] and n.version != "original"),
                      key=lambda n: version_key(n.version), reverse=True)

    def plan(self, source, target="Latest"):
        from .combined import CombinedSource
        if isinstance(source, CombinedSource) and source.problems:
            raise PatchError('\n'.join(source.problems))
        from .dcp_automatic import DcpSource, plan
        if isinstance(source, DcpSource):
            return plan(source, target)
        from .solutions import SolutionSource, plan_solution
        if isinstance(source, SolutionSource):
            return plan_solution(self, source, target)
        # Dijkstra with a lexicographic (operations, download bytes) cost.
        best = {source.id: (0, 0)}
        paths = {source.id: ()}
        todo = [(0, 0, source.id)]
        while todo:
            steps, total, node = heapq.heappop(todo)
            if best[node] != (steps, total):
                continue
            for edge in sorted(self.edges, key=lambda e: e.asset.url):
                if edge.source != node or edge.target[:3] != source.id[:3]:
                    continue
                cost = (steps + 1, total + edge.asset.size)
                if edge.target not in best or cost < best[edge.target]:
                    best[edge.target], paths[edge.target] = cost, paths[node] + (edge,)
                    heapq.heappush(todo, (*cost, edge.target))
        versions = self.versions(source)
        if not versions:
            raise PatchError("No published targets are available.")
        latest = versions[0]
        if target == "Latest":
            candidates = [n for n in versions if n.id in best and version_key(n.version) >= version_key(source.version)]
            if not candidates:
                raise PatchError("No upgrade path is available for this binary.")
            destination = candidates[0]
        elif target == "Next version only":
            candidates = [n for n in reversed(versions) if best.get(n.id, (0,))[0] == 1 and version_key(n.version) > version_key(source.version)]
            if not candidates:
                raise PatchError("No next-version patch is available.")
            destination = candidates[0]
        else:
            candidates = [n for n in versions if n.version == clean_version(target)]
            if not candidates or candidates[0].id not in best:
                raise PatchError("No compatible path to this version. Select its required source or the original binary.")
            destination = candidates[0]
        return Plan(source, destination, paths[destination.id], latest, latest.id in best)


def file_hashes(path, algorithms=("sha256",), cancel=None, progress=None, *, label=None):
    size = Path(path).stat().st_size
    label = label or "Identifying " + Path(path).name
    digests = {a: hashlib.new(a) for a in algorithms}
    done = 0
    with open(path, "rb") as stream:
        while True:
            check_cancel(cancel)
            data = stream.read(CHUNK)
            if not data:
                break
            for digest in digests.values():
                digest.update(data)
            done += len(data)
            report(progress, label, done / max(size, 1))
    return {a: d.hexdigest() for a, d in digests.items()}


def matches(node, hashes, size):
    algorithm = "sha256" if "sha256" in node.hashes else "sha1"
    return (node.size is None or node.size == size) and hashes.get(algorithm) == node.hashes[algorithm]


def required_hashes(nodes):
    # SHA-1 aliases link historical records; only SHA-1-only candidates need it
    # for verification. Compute all necessary algorithms in a single read.
    return {"sha256" if "sha256" in node.hashes else "sha1" for node in nodes}


def verify_source(path, node, cancel=None, progress=None):
    check_cancel(cancel)
    identity = FileIdentity.read(path)
    if identity.inode and node.identified and node.identified.identity == identity:
        hashes = dict(node.identified.hashes)
    else:
        # Includes direct plans, changed files, and freshly unpacked discs.
        hashes = file_hashes(identity.path, required_hashes([node]), cancel, progress,
                             label="Verifying source " + identity.path.name)
        identity.check()
    if not matches(node, hashes, identity.size):
        raise PatchError("The selected source changed or no longer matches its detected version.")
    return identity


def _recognize_binary(path, catalog, cancel=None, progress=None, *, defer_chd=False):
    path = Path(path)
    if not path.is_file():
        raise PatchError("Select an existing binary.")
    from .chd import ChdSource, is_chd, inspect_chd, prepared_source
    from . import rvz
    if rvz.is_rvz(path):
        disc = rvz.inspect_rvz(path)
        if defer_chd:
            return [rvz.RvzSource()]
        if not any(n.id in catalog.available_ids and n.format == 'iso' and
                   (n.size is None or n.size == disc.size) for n in catalog.nodes.values()):
            return []
        with prepared_source(path, cancel=cancel, progress=progress) as (binary, _):
            return _recognize_binary(binary, catalog, cancel, progress)
    if is_chd(path):
        disc = inspect_chd(path)
        if defer_chd:
            return [ChdSource()]
        candidates = [n for n in catalog.nodes.values() if n.id in catalog.available_ids and n.format in ('iso', 'bin') and
                      (n.size is None or n.size == disc.size)]
        if not candidates:
            return []
        # DVD CHDs carry the extracted disc's SHA-1. This is a fast selection
        # hint, never authorization to patch: apply_plan hashes extracted bytes.
        if disc.sha1_hint and int(disc.sha1_hint, 16):
            hinted = [n for n in candidates if n.hashes.get('sha1') == disc.sha1_hint]
            if hinted:
                report(progress, 'CHD identified; disc bytes will be verified before patching.', 1)
                return sorted(hinted, key=lambda n: version_key(n.version), reverse=True)
            if all('sha1' in n.hashes for n in candidates):
                return []
        with prepared_source(path, cancel=cancel, progress=progress) as (binary, disc):
            hashes = file_hashes(binary, required_hashes(candidates), cancel, progress)
            return sorted([n for n in candidates if matches(n, hashes, binary.stat().st_size)],
                          key=lambda n: version_key(n.version), reverse=True)
    identity = FileIdentity.read(path)
    size = identity.size
    candidates = [n for n in catalog.nodes.values() if not n.source_parts and n.id in catalog.available_ids and (n.size is None or n.size == size)]
    if not candidates:
        return []
    algorithms = required_hashes(candidates)
    hashes = file_hashes(identity.path, algorithms, cancel, progress)
    identity.check()
    identified = Identification(identity, tuple(hashes.items()))
    return sorted([replace(n, identified=identified) for n in candidates if matches(n, hashes, size)],
                  key=lambda n: version_key(n.version), reverse=True)


def recognize(path, catalog, cancel=None, progress=None, *, defer_chd=False):
    from .combined import recognize as recognize_combined
    if any(n.source_parts for n in catalog.nodes.values()):
        selected = Path(path)
        if selected.is_dir():
            return [node for _, node in scan_root(selected, catalog, cancel, progress, defer_chd=defer_chd)]
        ordinary = _recognize_binary(selected, catalog, cancel, progress, defer_chd=defer_chd)
        if ordinary:
            # Continue through the existing grouped-file recognizer where needed.
            if not any(n.id[:3] in catalog.grouped_families for n in ordinary if hasattr(n, 'id')):
                return ordinary
        combined = recognize_combined(selected, catalog, cancel, progress)
        if combined:
            return combined
    from .dcp_automatic import recognize as recognize_dcp
    found = recognize_dcp(path, catalog.dcp_profiles, cancel, progress)
    if found:
        return found
    if catalog.dcp_profiles and Path(path).suffix.lower() in ('.cue','.gdi') and not catalog.active_solutions:
        return []
    from .solutions import recognize_selection
    if catalog.solutions or Path(path).suffix.lower() in ('.cue', '.gdi'):
        return recognize_selection(path, catalog, cancel, progress, defer_chd=defer_chd)
    return _recognize_binary(path, catalog, cancel, progress, defer_chd=defer_chd)


def scan_root(root, catalog, cancel=None, progress=None, *, defer_chd=False):
    result = _scan_root(root, catalog, cancel, progress, defer_chd=defer_chd)
    from .combined import recognize as recognize_combined
    families = {node.id[:3] for _, node in result if hasattr(node, 'id')}
    if any(n.source_parts for n in catalog.nodes.values()):
        result.extend((Path(root) / node.source_parts[0][0], node)
                      for node in recognize_combined(root, catalog, cancel, progress)
                      if node.id[:3] not in families)
    if catalog.dcp_profiles:
        from .dcp_automatic import recognize as recognize_dcp
        for path in sorted(Path(root).iterdir()):
            check_cancel(cancel)
            if path.suffix.lower() in ('.cue', '.gdi'):
                try:
                    result.extend((path,n) for n in recognize_dcp(path,catalog.dcp_profiles,cancel,progress))
                except (PatchError,OSError) as exc:
                    report(progress,'Skipped '+path.name+': '+str(exc),None)
    return result


def _scan_root(root, catalog, cancel=None, progress=None, *, defer_chd=False):
    from .solutions import scan_folder
    if catalog.solutions:
        return scan_folder(root, catalog, cancel, progress, defer_chd=defer_chd)
    from .chd import ChdError
    from .rvz import RvzError
    result = []
    for path in sorted(Path(root).iterdir()):
        check_cancel(cancel)
        if not path.is_file() or path.is_symlink() or path.resolve() == Path(sys.executable).resolve():
            continue
        try:
            for node in _recognize_binary(path, catalog, cancel, progress, defer_chd=defer_chd):
                result.append((path, node))
        except (PermissionError, FileNotFoundError, OSError):
            continue
        except (ChdError, RvzError) as exc:
            report(progress, 'Skipped ' + path.name + ': ' + str(exc), None)
    return result


def application_root():
    if sys.platform == 'darwin' and getattr(sys, 'frozen', False):
        from .macos import app_bundle
        bundle = app_bundle()
        if bundle:
            return bundle.parent
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]


def assert_immutable(previous, current):
    old_dlc = {(r['repo'], r['tag']): r['ps3_dlc'] for r in previous.data.get('releases', []) if r.get('ps3_dlc')}
    new_dlc = {(r['repo'], r['tag']): r.get('ps3_dlc') for r in current.data.get('releases', [])}
    for key, value in old_dlc.items():
        if new_dlc.get(key) != value:
            raise PatchError('Catalog removed or changed published DLC metadata.')
    old_dcp = {(r['repo'],r['tag']):r for r in previous.data.get('dcp_releases',[])}
    new_dcp = {(r['repo'],r['tag']):r for r in current.data.get('dcp_releases',[])}
    if any(new_dcp.get(k) != value for k,value in old_dcp.items()):
        raise PatchError('Catalog removed or changed an Automatic DCP release identity.')
    old = {e.asset.url: e for e in previous.edges + previous.withdrawn_edges}
    new = {e.asset.url: e for e in current.edges + current.withdrawn_edges}
    if not {e.asset.url for e in previous.withdrawn_edges} <= {e.asset.url for e in current.withdrawn_edges}:
        raise PatchError("Catalog reactivated or removed a withdrawn patch record.")
    for url, edge in old.items():
        if url not in new or new[url] != edge:
            raise PatchError("Catalog removed or changed an existing patch: " + edge.asset.name)
    for key, node in previous.nodes.items():
        updated = current.nodes.get(key)
        if updated is None or updated.source_parts != node.source_parts or any(updated.hashes.get(a) != v for a, v in node.hashes.items()) or (node.size is not None and updated.size != node.size):
            raise PatchError("Catalog changed a known binary identity.")
    for key, solution in previous.solutions.items():
        if current.solutions.get(key) != solution:
            raise PatchError("Catalog removed or changed a published patch solution.")


def load_catalog(cache=None):
    cached = (Path(cache) if cache else cache_directory()) / "catalog.json"
    for path in (cached, RESOURCE_DIR / "catalog.json"):
        try:
            return Catalog(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, PatchError):
            continue
    return Catalog({"schema_version": 1, "releases": []})


def refresh_catalog(client=None, cache=None, cancel=None):
    client = client or GitHubClient()
    current = Catalog(client.json(CATALOG_URL, cancel))
    assert_immutable(load_catalog(cache), current)
    check_cancel(cancel)
    atomic_json((Path(cache) if cache else cache_directory()) / "catalog.json", current.data)
    return current


def apply_plan(source, output, plan, catalog, client=None, cache=None, cancel=None, progress=None, chd_output=False, rvz_output=False):
    if chd_output and rvz_output:
        raise PatchError('Choose one output format.')
    from .combined import CombinedSource, apply as apply_combined
    if isinstance(plan.source, CombinedSource):
        if chd_output or rvz_output:
            raise PatchError('Combined sources produce an ordinary file, not a compressed disc.')
        return apply_combined(source, output, plan, catalog, client, cache, cancel, progress)
    from .dcp_automatic import DcpPlan, apply as apply_dcp
    if isinstance(plan,DcpPlan):
        if rvz_output:
            raise PatchError('RVZ output is only for GameCube/Wii ISO patches.')
        if Path(source).resolve() != plan.source.descriptor.resolve():
            raise PatchError('Automatic DCP source changed since selection.')
        return apply_dcp(plan,output,format='CHD' if chd_output else 'GDI',
                         client=client,cache=cache,cancel=cancel,progress=progress)
    from .solutions import SolutionPlan, apply_solution
    if isinstance(plan, SolutionPlan):
        if chd_output or rvz_output:
            raise PatchError("Multi-file solutions save a folder; compressed output is not supported.")
        return apply_solution(source, output, plan, catalog, client, cache, cancel, progress)
    if plan.source.id[:3] in catalog.grouped_families:
        raise PatchError("This file belongs to a multi-file solution. Select its complete folder.")
    from .chd import prepared_source, companion_cue
    source = Path(source).resolve()
    output = output_path(output, (source,))
    with prepared_source(source, output.parent, cancel, progress) as (binary, disc):
        if not chd_output and not rvz_output:
            companion_cue(output, disc)
        return _apply_plan_binary(binary, output, plan, catalog, client, cache, cancel, progress, chd_output, disc, rvz_output)


def _apply_plan_binary(source, output, plan, catalog, client, cache, cancel, progress, chd_output, disc, rvz_output=False):
    from .chd import output_disc, compress_verified, publish_disc
    source = Path(source).resolve()
    output = output_path(output, (source,))
    if rvz_output:
        from .rvz import is_game_disc
        if plan.target.format != 'iso' or plan.target.platform.lower() not in ('gamecube', 'gc', 'nintendo gamecube', 'wii', 'nintendo wii') or not is_game_disc(source):
            raise PatchError('RVZ output is only for GameCube/Wii ISO patches.')
    if not plan.edges:
        raise PatchError("This binary is already at the selected version.")
    identity = verify_source(source, plan.source, cancel, progress)
    # For legacy records without published sizes, VCDIFF header sizes are filled
    # during catalog import. Reject missing bounds before writing a chain.
    sizes = [catalog.nodes[e.target].size for e in plan.edges]
    if any(s is None for s in sizes):
        raise PatchError("This legacy patch is missing its output size. Use manual Apply xdelta or update the catalog.")
    layout = output_disc(source, sizes[-1], disc, plan.target.format) if chd_output else None
    peak = max(size + (sizes[i - 1] if i else 0) for i, size in enumerate(sizes))
    if chd_output:
        peak = max(peak, 3 * sizes[-1])  # patched disc, compressed CHD, round-trip disc
    if rvz_output:
        peak = max(peak, 3*sizes[-1]+16*1024**2)
    if shutil.disk_usage(output.parent).free < peak + 64 * 1024 * 1024:
        raise PatchError("Not enough free space for the patch sequence and intermediate files.")
    client, cache = client or GitHubClient(), Path(cache) if cache else cache_directory()
    downloads = [client.download(e.asset, cache, cancel, progress) for e in plan.edges]
    with engine_context(client, cache, cancel, progress) as engine:
        with tempfile.TemporaryDirectory(prefix=".retro-trans-", dir=str(output.parent)) as stage:
            previous = source
            for index, (edge, delta) in enumerate(zip(plan.edges, downloads)):
                check_cancel(cancel)
                target = catalog.nodes[edge.target]
                temporary = Path(stage) / ("step-{}.part".format(index))
                def step_progress(message, fraction):
                    report(progress, "Step {}/{}: {}".format(index + 1, len(plan.edges), message), fraction)
                if index == 0:
                    identity.check()  # Downloads may have taken several minutes.
                decode(engine, previous, delta, temporary, target.size, cancel, step_progress)
                if index == 0:
                    identity.check()
                hashes = file_hashes(temporary, required_hashes([target]), cancel, step_progress,
                                     label="Verifying patched output " + target.version)
                if not matches(target, hashes, temporary.stat().st_size):
                    raise PatchError("Intermediate output failed verification at version " + target.version)
                if previous != source:
                    previous.unlink()
                previous = temporary
            check_cancel(cancel)
            if chd_output:
                packed = Path(stage) / 'verified.chd'
                compress_verified(previous, packed, layout, cancel, progress)
                previous = packed
            if rvz_output:
                from .rvz import compress_verified as compress_rvz
                packed = Path(stage) / 'verified.rvz'
                compress_rvz(previous, packed, cancel, progress)
                previous = packed
            if chd_output or rvz_output:
                publish_output(previous, output)
            else:
                publish_disc(previous, output, disc)
    report(progress, "Saved and verified " + plan.target.version, 1)
    return output
