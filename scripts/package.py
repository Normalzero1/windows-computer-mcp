"""Standard-library release builder and strict verifier. No runtime state is packaged."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import tomllib
import zipfile

PRODUCT = 'windows-computer-mcp'
ROOT_FILES = {'pyproject.toml', 'uv.lock', '.python-version', 'README.ko.md', 'README.md', 'CHANGELOG.md', 'CONTRIBUTING.md', 'SECURITY.md', 'LICENSE', 'NOTICE', '.gitignore', '.gitattributes'}
SUFFIXES = {'src': {'.py', '.html', '.css', '.js'}, 'scripts': {'.ps1', '.py'}, 'config': {'.json'},
            'deploy': {'.json', '.nsi'}, 'docs': {'.md'}, 'tests': {'.py', '.ps1', '.html', '.cs'}, 'native': {'.cs'}}


def safe_name(name):
    path = PurePosixPath(name)
    if not name or name != path.as_posix() or path.is_absolute() or '\\' in name or ':' in name:
        raise ValueError('Unsafe archive path')
    for part in path.parts:
        if part in ('.', '..') or part.endswith(('.', ' ')) or re.search(r'[\x00-\x1f<>"|?*]', part):
            raise ValueError('Unsafe archive path')
        if re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', part, re.I):
            raise ValueError('Unsafe device path')
    return path


def permitted(name):
    path = safe_name(name)
    return name in ROOT_FILES or (path.parts[0] in SUFFIXES and path.suffix in SUFFIXES[path.parts[0]]
        and not any(p.startswith('.') or p == '__pycache__' for p in path.parts))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_content(name, data):
    # Decode raw bytes: read_text() silently repairs CRCRLF via universal newlines,
    # concealing broken release files which uv will reject during installation.
    if b'\r\r\n' in data:
        raise ValueError(f'Invalid release content: {name}: duplicated carriage return')
    if name in ('pyproject.toml', 'uv.lock'):
        try:
            return tomllib.loads(data.decode('utf-8-sig'))
        except (UnicodeError, tomllib.TOMLDecodeError) as exc:
            raise ValueError(f'Invalid release content: {name}: {exc}') from exc


def build(source, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    files = {}
    for path in source.rglob('*'):
        name = path.relative_to(source).as_posix()
        if path.is_file() and permitted(name):
            if path.is_symlink() or any(p.is_junction() for p in [path, *path.parents] if p.is_relative_to(source)):
                raise ValueError('Links are not permitted')
            files[name] = path.read_bytes()
            validate_content(name, files[name])
    version = validate_content('pyproject.toml', files['pyproject.toml'])['project']['version']
    manifest = {'product': PRODUCT, 'version': version, 'files': {n: digest(v) for n, v in files.items()}}
    files['release.json'] = json.dumps(manifest, indent=2).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(name, data)
    output.with_suffix(output.suffix + '.sha256').write_text(digest(output.read_bytes()) + '\n', encoding='ascii')
    return manifest


def validate(files):
    try:
        manifest = json.loads(files['release.json'])
    except (KeyError, ValueError):
        raise ValueError('Missing/invalid release manifest') from None
    if manifest.get('product') != PRODUCT or not re.fullmatch(r'\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?', manifest.get('version', '')):
        raise ValueError('Wrong product or invalid version')
    expected = manifest.get('files', {})
    if not expected or set(files) != set(expected) | {'release.json'}:
        raise ValueError('Release file set mismatch')
    for name, checksum in expected.items():
        if not permitted(name) or digest(files[name]) != checksum:
            raise ValueError('Release checksum/path mismatch')
        validate_content(name, files[name])
    return manifest


def verify(source):
    source = Path(source)
    manifest = json.loads((source / 'release.json').read_text('utf-8-sig'))
    files = {'release.json': (source / 'release.json').read_bytes()}
    for name in manifest.get('files', {}):
        safe_name(name)
        path = source / name
        if not path.resolve().is_relative_to(source.resolve()):
            raise ValueError('Release path escapes root')
        files[name] = path.read_bytes()
    return validate(files)


def extract(archive_path, destination):
    destination = Path(destination)
    if destination.exists():
        raise ValueError('Extraction destination already exists')
    files, total = {}, 0
    with zipfile.ZipFile(archive_path) as archive:
        names = set()
        for item in archive.infolist():
            safe_name(item.filename)
            total += item.file_size
            if len(files) >= 5000 or total > 100 * 1024 * 1024 or item.file_size > 10 * 1024 * 1024:
                raise ValueError('Archive size limit exceeded')
            if item.filename.casefold() in names or stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError('Duplicate paths or links')
            names.add(item.filename.casefold())
            files[item.filename] = archive.read(item)
    manifest = validate(files)
    destination.mkdir(parents=True)
    for name, data in files.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['build', 'extract', 'verify'])
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path, nargs='?')
    args = parser.parse_args()
    result = verify(args.source) if args.command == 'verify' else globals()[args.command](args.source, args.destination)
    print(json.dumps({'product': result['product'], 'version': result['version']}))
