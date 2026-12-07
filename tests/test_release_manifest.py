import importlib.util
import json
from pathlib import Path
import zipfile

import pytest

spec = importlib.util.spec_from_file_location('package', Path(__file__).parents[1] / 'scripts/package.py')
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'C:/escape', 'src/../../escape', 'src/a:stream', 'src/CON', 'src/a.', 'src\\a'])
def test_unsafe_archive_paths_rejected(tmp_path, name):
    archive = tmp_path / 'bad.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr(name, 'bad')
    with pytest.raises(ValueError):
        package.extract(archive, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_package_excludes_secrets_checks_hash_and_product(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'pyproject.toml').write_text('[project]\nversion="0.1.0"')
    (source / 'uv.lock').write_text('version = 1\n')
    (source / '.python-version').write_text('3.12.14')
    (source / 'src').mkdir()
    (source / 'src/app.py').write_text('pass')
    (source / 'src/token.txt').write_text('secret')
    (source / 'shared').mkdir()
    (source / 'shared/token').write_text('secret')
    archive = tmp_path / 'release.zip'
    package.build(source, archive)
    manifest = package.extract(archive, tmp_path / 'out')
    assert manifest['product'] == 'windows-computer-mcp'
    assert not (tmp_path / 'out/shared').exists()
    assert not (tmp_path / 'out/src/token.txt').exists()
    (tmp_path / 'out/src/app.py').write_text('changed')
    with pytest.raises(ValueError, match='checksum'):
        package.verify(tmp_path / 'out')
    with zipfile.ZipFile(archive) as z:
        contents = {i.filename: z.read(i) for i in z.infolist()}
    manifest['product'] = 'unrelated'
    contents['release.json'] = json.dumps(manifest).encode()
    with zipfile.ZipFile(archive, 'w') as z:
        for name, data in contents.items():
            z.writestr(name, data)
    with pytest.raises(ValueError, match='product'):
        package.extract(archive, tmp_path / 'other')


@pytest.fixture
def release_source(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'pyproject.toml').write_bytes(b'[project]\r\nversion = "0.1.0"\r\n')
    (source / 'uv.lock').write_bytes(b'version = 1\r\n')
    (source / 'scripts').mkdir()
    (source / 'scripts/install.ps1').write_bytes(b"Write-Output 'install'\r\n")
    return source


@pytest.mark.parametrize('name', ['pyproject.toml', 'uv.lock', 'scripts/install.ps1'])
def test_build_rejects_duplicated_carriage_returns_before_writing_archive(tmp_path, release_source, name):
    path = release_source / name
    path.write_bytes(path.read_bytes().replace(b'\r\n', b'\r\r\n'))
    archive = tmp_path / 'release.zip'
    with pytest.raises(ValueError, match='Invalid release content'):
        package.build(release_source, archive)
    assert not archive.exists()
    assert not archive.with_suffix('.zip.sha256').exists()


@pytest.mark.parametrize('name', ['pyproject.toml', 'uv.lock'])
def test_extract_rejects_invalid_toml_even_when_checksum_matches(tmp_path, release_source, name):
    archive = tmp_path / 'release.zip'
    package.build(release_source, archive)
    with zipfile.ZipFile(archive) as z:
        contents = {n: z.read(n) for n in z.namelist()}
    contents[name] += b'broken = [\n'
    manifest = json.loads(contents['release.json'])
    manifest['files'][name] = package.digest(contents[name])
    contents['release.json'] = json.dumps(manifest).encode()
    with zipfile.ZipFile(archive, 'w') as z:
        for n, data in contents.items():
            z.writestr(n, data)
    with pytest.raises(ValueError, match='Invalid release content'):
        package.extract(archive, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


@pytest.mark.parametrize('newline', [b'\n', b'\r\n'])
def test_release_round_trip_preserves_valid_raw_bytes(tmp_path, release_source, newline):
    for path in release_source.rglob('*'):
        if path.is_file():
            path.write_bytes(path.read_bytes().replace(b'\r\n', newline))
    archive = tmp_path / 'release.zip'
    package.build(release_source, archive)
    package.extract(archive, tmp_path / 'out')
    package.verify(tmp_path / 'out')
    for path in release_source.rglob('*'):
        if path.is_file():
            assert (tmp_path / 'out' / path.relative_to(release_source)).read_bytes() == path.read_bytes()
