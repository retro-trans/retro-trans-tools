"""Explicit multi-file patch solutions; all outputs are published as one folder."""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

from .core import (CHUNK, GitHubClient, PatchError, cache_directory, check_cancel,
                   decode, engine_context, output_path, publish_output, report,
                   safe_name, valid_hash, valid_size)

DIRECTORY_MIN_VERSION = '0.5.28'


def output_name(value):
    value = safe_name(value)
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", value.split('.')[0]):
        raise PatchError("A solution contains a reserved Windows filename.")
    return value


def solution_path(item, key):
    name = output_name(item[key])
    if 'directory' not in item:
        return name
    directory = item['directory']
    if not isinstance(directory, str) or len(directory) + len(name) + 1 > 200:
        raise PatchError('Invalid solution directory.')
    return '/'.join([*(output_name(part) for part in directory.split('/')), name])


def add_solution_path(paths, name):
    folded = name.casefold()
    if any(folded == path or folded.startswith(path + '/') or path.startswith(folded + '/')
           for path in paths):
        raise PatchError('Solution output paths must be unique and cannot overlap.')
    paths.add(folded)


def local_file(root, path):
    """Reject linked components and directories below the selected folder."""
    try:
        relative = path.relative_to(root)
        member = path
        for _ in relative.parts:
            info = member.lstat()
            if (stat.S_ISLNK(info.st_mode) or
                    getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return False
            member = member.parent
        return bool(relative.parts) and path.is_file()
    except (OSError, ValueError):
        return False


def missing_copies(root, copies):
    return [item.name for item in copies if not local_file(root, root / item.name)
            or (root / item.name).stat().st_size != item.size]


def validate_solutions(manifest, legacy=False):
    from .catalog import text_field, version_key
    schema = manifest.get('schema_version', 1)
    if schema != 2 and not (schema == 3 and 'solutions' in manifest):
        if 'solutions' in manifest:
            raise PatchError("Multi-file solutions require manifest schema_version 2.")
        return
    if legacy:
        raise PatchError("Multi-file solutions require complete SHA-256 metadata.")
    solutions = manifest.get('solutions')
    if not isinstance(solutions, list) or not solutions:
        raise PatchError("Manifest v2 requires explicit patch solutions.")
    ids = set()
    for solution in solutions:
        try:
            if not isinstance(solution, dict):
                raise PatchError("Invalid patch solution.")
            identity = solution['id']
            if not isinstance(identity, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}', identity):
                raise PatchError("Solution IDs must be stable lowercase slugs.")
            for key in ('name', 'edition', 'language'):
                text_field(solution[key], key)
            key = (identity, solution['language'])
            if key in ids:
                raise PatchError("Duplicate patch solution.")
            ids.add(key)
            files = solution['files']
            if not isinstance(files, list) or len(files) < 2:
                raise PatchError("A multi-file solution needs at least two components.")
            names, editions = set(), set()
            for component in files:
                name = solution_path(component, 'output_name')
                edition = text_field(component['edition'], 'component edition')
                if edition in editions:
                    raise PatchError("Solution component editions must be unique.")
                add_solution_path(names, name)
                editions.add(edition)
                patches = [p for p in manifest['patches'] if p['edition'] == edition and
                           p['language'] == solution['language']]
                if not patches:
                    raise PatchError("Solution references a missing component: " + edition)
                identities = {(p['target_sha256'].lower(), p['target_bytes'], p['target_format']) for p in patches}
                if len(identities) != 1:
                    raise PatchError("Solution component has conflicting target identities.")
            copies = solution.get('copy_files', [])
            if not isinstance(copies, list):
                raise PatchError("Invalid unchanged-file list.")
            for item in copies:
                add_solution_path(names, solution_path(item, 'name'))
                valid_hash(item['sha256'])
                valid_size(item['bytes'])
                if 'source' in item:
                    raise PatchError("Private file paths must not appear in a published solution.")
            if any('/' in name for name in names) and (
                    'min_app_version' not in manifest or
                    version_key(manifest['min_app_version']) < version_key(DIRECTORY_MIN_VERSION)):
                raise PatchError('Solution subfolders require Retro Trans ' + DIRECTORY_MIN_VERSION + ' or later.')
        except (KeyError, TypeError) as exc:
            raise PatchError("Incomplete patch solution metadata.") from exc


@dataclass(frozen=True)
class Component:
    name: str
    target: tuple


@dataclass(frozen=True)
class CopyFile:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Solution:
    id: tuple
    game_name: str
    name: str
    edition: str
    language: str
    version: str
    files: tuple
    copy_files: tuple
    format: str = 'folder'


@dataclass
class SolutionSource:
    family: tuple
    definition: Solution
    root: Path
    # Component edition -> (exact local path, recognized Binary).
    found: dict
    problems: tuple = ()

    @property
    def version(self):
        versions = {node.version for _, node in self.found.values()}
        return next(iter(versions)) if len(versions) == 1 else 'mixed versions'

    @property
    def label(self):
        return '{} / {} / {} / {} ({} files{})'.format(
            self.definition.game_name, self.definition.edition, self.definition.language,
            self.version, len(self.definition.files), ', incomplete' if self.problems else '')


@dataclass(frozen=True)
class SolutionPlan:
    source: SolutionSource
    target: Solution
    # (output filename, source path, ordinary binary Plan)
    parts: tuple
    latest: Solution
    latest_reachable: bool

    @property
    def edges(self):
        return tuple(edge for _, _, plan in self.parts for edge in plan.edges)

    @property
    def summary(self):
        text = '{} → {} • {} files, {} xdelta operations'.format(
            self.source.version, self.target.version, len(self.parts), len(self.edges))
        if self.target.version != self.latest.version:
            text += ' (latest published: {})'.format(self.latest.version)
            if not self.latest_reachable:
                text += ' — no complete compatible route to that version.'
        return text

    @property
    def details(self):
        rows = [self.target.name, self.summary, '']
        for name, path, plan in self.parts:
            rows.extend([name + ': ' + plan.summary, '  Source: ' + path.name])
            rows.extend('  ' + edge.asset.name for edge in plan.edges)
            if not plan.edges:
                rows.append('  Already at target; verified copy.')
        if self.target.copy_files:
            rows += ['', '{} unchanged files copied and verified:'.format(len(self.target.copy_files))]
            rows.extend('  ' + item.name for item in self.target.copy_files)
        return '\n'.join(rows)


def load_solutions(catalog):
    from .catalog import clean_version
    catalog.solutions, catalog.active_solutions, catalog.grouped_families = {}, set(), set()
    active_targets = {edge.target for edge in catalog.edges}
    for retired, releases in ((False, catalog.data['releases']), (True, catalog.data.get('withdrawn_releases', []))):
        for release in releases:
            manifest = release['manifest']
            for row in manifest.get('solutions', []):
                version = clean_version(manifest['version'])
                key = (manifest['game_id'], row['id'], row['language'], version)
                files = tuple(Component(solution_path(c, 'output_name'), (manifest['game_id'], c['edition'], row['language'], version))
                              for c in row['files'])
                copies = tuple(CopyFile(solution_path(c, 'name'), c['bytes'], c['sha256'].lower()) for c in row.get('copy_files', []))
                solution = Solution(key, manifest['game_name'], row['name'], row['edition'], row['language'], version, files, copies)
                if key in catalog.solutions and catalog.solutions[key] != solution:
                    raise PatchError("Conflicting published patch solutions.")
                catalog.solutions[key] = solution
                catalog.grouped_families.update(c.target[:3] for c in files)
                if not retired and all(c.target in active_targets for c in files):
                    catalog.active_solutions.add(key)
    # Component identities are stable across releases, just like single binaries.
    families = {}
    for solution in catalog.solutions.values():
        signature = frozenset(c.target[:3] for c in solution.files)
        previous = families.setdefault(solution.id[:3], signature)
        if previous != signature:
            raise PatchError("A solution changed its required components. Use a new solution ID.")


def solution_versions(catalog, source):
    from .catalog import version_key
    return sorted((s for s in catalog.solutions.values() if s.id in catalog.active_solutions and
                   s.id[:3] == source.family), key=lambda s: version_key(s.version), reverse=True)


def scan_folder(root, catalog, cancel=None, progress=None, selected=None, known=None, *, defer_chd=False):
    from .catalog import _recognize_binary, version_key
    from .chd import ChdError, ChdSource, is_chd
    from .rvz import RvzSource, RvzError, is_rvz
    root = Path(root).resolve()
    if not root.is_dir():
        raise PatchError("Choose a folder containing the original files.")
    matches, singles = {}, []
    executable = Path(sys.executable).resolve()
    nested_paths = {root / component.name for key in catalog.active_solutions
                    for component in catalog.solutions[key].files if '/' in component.name}
    for path in sorted(root.iterdir()) + sorted(nested_paths):
        check_cancel(cancel)
        if not local_file(root, path) or path == executable:
            continue
        try:
            nodes = known[path] if known is not None and path in known else _recognize_binary(
                path, catalog, cancel, progress, defer_chd=defer_chd)
            compressed = bool(nodes) and (is_chd(path) or is_rvz(path))
            for node in nodes:
                if isinstance(node, (ChdSource, RvzSource)):
                    if path.parent == root:
                        singles.append((path, node))
                    continue
                if node.id[:3] in catalog.grouped_families:
                    if not compressed:  # A group is an explicit set of raw files.
                        matches.setdefault(node.id[:3], []).append((path, node))
                elif path.parent == root:
                    singles.append((path, node))
        except OSError:
            continue
        except (ChdError, RvzError) as exc:
            report(progress, 'Skipped ' + path.name + ': ' + str(exc), None)
    groups, seen = [], set()
    for solution in sorted(catalog.solutions.values(), key=lambda s: version_key(s.version), reverse=True):
        family = solution.id[:3]
        if solution.id not in catalog.active_solutions or family in seen:
            continue
        seen.add(family)
        required = []
        for component in solution.files:
            candidates = matches.get(component.target[:3], ())
            if '/' in component.name:
                candidates = [(p, n) for p, n in candidates if p == root / component.name]
            else:
                candidates = [(p, n) for p, n in candidates if p.parent == root]
            required.append((component, candidates))
        if not any(candidates for _, candidates in required):
            continue
        if selected and not any(p == selected for _, candidates in required for p, _ in candidates):
            continue
        found, problems = {}, []
        for component, candidates in required:
            # Equal bytes can be valid under several published version labels.
            by_path = {}
            for path, node in sorted(candidates, key=lambda item: version_key(item[1].version)):
                by_path[path] = node
            if len(by_path) == 1:
                found[component.target[1]] = next(iter(by_path.items()))
            else:
                problems.append(('Missing or unrecognized: ' if not by_path else 'Multiple matching files for: ') + component.name)
        groups.append((root, SolutionSource(family, solution, root, found, tuple(problems))))
    return groups + [(p, n) for p, n in singles if selected is None or p == selected]


def recognize_selection(path, catalog, cancel=None, progress=None, *, defer_chd=False):
    from .catalog import _recognize_binary
    from .chd import ChdSource
    from .rvz import RvzSource
    path = Path(path).resolve()
    if path.is_dir():
        # File results need their own paths; folder selection is for groups only.
        return [n for _, n in scan_folder(path, catalog, cancel, progress, defer_chd=defer_chd) if isinstance(n, SolutionSource)]
    nodes = _recognize_binary(path, catalog, cancel, progress, defer_chd=defer_chd)
    if any(isinstance(n, (ChdSource, RvzSource)) for n in nodes):
        return nodes
    if any(n.id[:3] in catalog.grouped_families for n in nodes):
        roots = {path.parent}
        for key in catalog.active_solutions:
            for component in catalog.solutions[key].files:
                parts = Path(component.name).parts
                if len(parts) > 1 and tuple(part.casefold() for part in path.parts[-len(parts):]) == tuple(
                        part.casefold() for part in parts) and len(path.parts) > len(parts):
                    roots.add(path.parents[len(parts) - 1])
        return [n for root in sorted(roots) for _, n in scan_folder(
            root, catalog, cancel, progress, path, {path: nodes}, defer_chd=defer_chd)]
    if path.suffix.lower() in ('.cue', '.gdi') and not nodes:
        if not catalog.active_solutions:
            raise PatchError('The current catalog has no complete disc patches. Click Refresh catalog, then select the CUE/GDI again.')
        groups = [n for _, n in scan_folder(path.parent, catalog, cancel, progress, defer_chd=defer_chd) if isinstance(n, SolutionSource)]
        if not groups:
            raise PatchError('No supported disc set was found beside this CUE/GDI. Keep the descriptor and its tracks in the same folder, and refresh the catalog.')
        return groups
    return [n for n in nodes if n.id[:3] not in catalog.grouped_families]


def plan_solution(catalog, source, target='Latest'):
    from .catalog import Plan, clean_version, version_key
    if source.problems:
        raise PatchError('The patch solution is incomplete. ' + '; '.join(source.problems))
    versions = solution_versions(catalog, source)
    if not versions:
        raise PatchError('No published patch solutions are available.')
    reachable = {}
    for solution in versions:
        parts = []
        for component in solution.files:
            path, node = source.found[component.target[1]]
            try:
                destination = catalog.nodes[component.target]
                if node.size == destination.size and node.hashes.get('sha256') == destination.hashes.get('sha256'):
                    # Unchanged tracks can have several version labels. Identical
                    # bytes need no delta, including when selecting an old set.
                    plan = Plan(node, destination, (), catalog.versions(node)[0])
                else:
                    plan = catalog.plan(node, solution.version)
            except PatchError:
                break
            parts.append((component.name, path, plan))
        else:
            if not missing_copies(source.root, solution.copy_files):
                reachable[solution.id] = tuple(parts)
    def no_reverse(parts):
        return all(not p.edges or version_key(p.target.version) >= version_key(p.source.version) for _, _, p in parts)
    if target == 'Latest':
        candidates = [s for s in versions if s.id in reachable and no_reverse(reachable[s.id])]
    elif target == 'Next version only':
        candidates = [s for s in reversed(versions) if s.id in reachable and no_reverse(reachable[s.id]) and
                      any(p.edges for _, _, p in reachable[s.id]) and all(len(p.edges) <= 1 for _, _, p in reachable[s.id])]
    else:
        candidates = [s for s in versions if s.version == clean_version(target) and s.id in reachable]
    if not candidates:
        missing = missing_copies(source.root, versions[0].copy_files)
        reason = (' Missing or changed unchanged files: ' + ', '.join(missing)) if missing else ''
        raise PatchError('No complete compatible route to this version.' + reason)
    destination = candidates[0]
    return SolutionPlan(source, destination, reachable[destination.id], versions[0], versions[0].id in reachable)


def copy_verified(source, output, size, sha256, cancel=None, progress=None):
    digest, done = hashlib.sha256(), 0
    with open(source, 'rb') as reader, open(output, 'xb') as writer:
        while True:
            check_cancel(cancel)
            chunk = reader.read(CHUNK)
            if not chunk:
                break
            done += len(chunk)
            if done > size:
                raise PatchError('Source changed while copying: ' + Path(source).name)
            digest.update(chunk)
            writer.write(chunk)
            report(progress, 'Copying and verifying ' + Path(source).name, done / max(size, 1))
    if done != size or digest.hexdigest() != sha256:
        raise PatchError('File verification failed: ' + Path(source).name)


def publish_directory(stage, output):
    if os.name == 'nt':
        os.rename(stage, output)  # Atomically refuses even an existing empty folder.
        return
    output.mkdir()  # Reserve exclusively on platforms where rename replaces folders.
    try:
        for path in stage.iterdir():
            if path.is_dir():
                publish_directory(path, output / path.name)
            else:
                publish_output(path, output / path.name)
    except BaseException:
        shutil.rmtree(output)
        raise


def apply_solution(source, output, plan, catalog, client=None, cache=None, cancel=None, progress=None):
    from .catalog import file_hashes, matches, required_hashes, verify_source
    output = output_path(output)
    if not plan.edges:
        raise PatchError('All files are already at the selected version.')
    root = plan.source.root
    selected = Path(source).resolve()
    inputs = [p for _, p, _ in plan.parts] + [root / c.name for c in plan.target.copy_files]
    if selected != root and selected.parent != root and selected not in inputs:
        raise PatchError('The selected folder changed. Identify the file set again.')
    if len({p.resolve() for p in inputs}) != len(inputs):
        raise PatchError('Each solution component needs a separate source file.')
    for path in inputs:
        if not local_file(root, path):
            raise PatchError('A required file is missing or outside the selected folder: ' + path.name)
    sizes = [catalog.nodes[e.target].size for e in plan.edges]
    if any(size is None for size in sizes):
        raise PatchError('A solution patch is missing its output size.')
    final_size = sum(p.target.size for _, _, p in plan.parts) + sum(c.size for c in plan.target.copy_files)
    # Completed files plus two largest intermediates; reserve conservatively.
    peak = final_size + 2 * max(sizes) + 64 * 1024 * 1024
    if shutil.disk_usage(output.parent).free < peak:
        raise PatchError('Not enough free space for the complete patched folder and intermediate files.')
    identities = {path: verify_source(path, part.source, cancel, progress) for _, path, part in plan.parts}
    client, cache = client or GitHubClient(), Path(cache) if cache else cache_directory()
    with tempfile.TemporaryDirectory(prefix='.retro-trans-solution-', dir=str(output.parent)) as temporary:
        stage = Path(temporary)
        result = stage / 'result'
        result.mkdir()
        # Copy only explicitly declared unchanged files, never unrelated folder contents.
        for item in plan.target.copy_files:
            destination = result / item.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            copy_verified(root / item.name, destination, item.size, item.sha256, cancel, progress)
        downloads = {e.asset.url: client.download(e.asset, cache, cancel, progress) for e in plan.edges}
        with engine_context(client, cache, cancel, progress) as engine:
            step = 0
            for name, path, part in plan.parts:
                previous = path
                for edge in part.edges:
                    check_cancel(cancel)
                    step += 1
                    target = catalog.nodes[edge.target]
                    intermediate = stage / ('step-{}.part'.format(step))
                    def step_progress(message, fraction):
                        report(progress, '{} • Step {}/{}: {}'.format(name, step, len(plan.edges), message), fraction)
                    if previous == path:
                        identities[path].check()
                    decode(engine, previous, downloads[edge.asset.url], intermediate, target.size, cancel, step_progress)
                    if previous == path:
                        identities[path].check()
                    hashes = file_hashes(intermediate, required_hashes([target]), cancel, step_progress,
                                         label='Verifying patched output ' + target.version)
                    if not matches(target, hashes, intermediate.stat().st_size):
                        raise PatchError('Intermediate output failed verification: ' + name + ' / ' + target.version)
                    if previous != path:
                        previous.unlink()
                    previous = intermediate
                destination = result / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                if previous == path:
                    copy_verified(path, destination, part.target.size, part.target.hashes['sha256'], cancel, progress)
                else:
                    os.rename(previous, destination)
        check_cancel(cancel)
        publish_directory(result, output)
    report(progress, 'Saved and verified complete patch solution ' + plan.target.version, 1)
    return output
