"""The app exposes working source and a verifiable code bundle."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from ndis_reproducibility import source_inventory, source_bundle, ACTIVE_FILES

ROOT = Path(__file__).resolve().parents[1]


def test_bundle_matches_working_source_and_contains_equations():
    entries = source_inventory(ROOT)
    files = {entry['path']: entry for entry in entries}
    assert all(name in files for _, name in ACTIVE_FILES)
    assert 'docs/calculations.md' in files and 'requirements.txt' in files
    assert not any(name.startswith(('data/', 'outputs/', '.git/')) or 'secrets' in name for name in files)
    payload, signature = source_bundle(entries)
    with ZipFile(BytesIO(payload)) as archive:
        manifest = json.loads(archive.read('source_manifest.json'))
        assert manifest['snapshot_sha256'] == signature
        assert set(archive.namelist()) == set(files) | {'source_manifest.json'}
        for entry in manifest['files']:
            actual = archive.read(entry['path'])
            assert actual == (ROOT / entry['path']).read_bytes()
            assert sha256(actual).hexdigest() == entry['sha256']


def test_bundle_snapshot_changes_when_working_source_changes():
    first = [{'path': 'app/example.py', 'data': b'value = 1\n',
              'size_bytes': 10, 'sha256': sha256(b'value = 1\n').hexdigest()}]
    changed = [{'path': 'app/example.py', 'data': b'value = 2\n',
                'size_bytes': 10, 'sha256': sha256(b'value = 2\n').hexdigest()}]
    assert source_bundle(first)[1] != source_bundle(changed)[1]
