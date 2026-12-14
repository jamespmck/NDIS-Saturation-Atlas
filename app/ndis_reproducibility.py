"""Inspectable working source and mathematical definitions for the local app."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pandas as pd
import streamlit as st

SOURCE_DIRS = ('app', 'src', 'scripts', 'tools', 'analysis', 'tests', 'notebooks', 'docs', 'metadata', '.github/workflows')
SOURCE_SUFFIXES = {'.py', '.ps1', '.sh', '.sql', '.js', '.ts', '.tsx', '.jsx',
                   '.css', '.html', '.r', '.ipynb', '.md', '.txt', '.toml', '.yaml', '.yml', '.json', '.csv'}
ROOT_FILES = ('README.md', 'CHANGELOG.md', 'requirements.txt', 'pyproject.toml',
              'Dockerfile', 'setup.py', 'setup.cfg', 'pytest.ini', '.streamlit/config.toml')
SKIP_DIRS = {'__pycache__', 'node_modules', 'venv', 'env', 'outputs', 'data'}
ACTIVE_FILES = (
    ('Navigation and filters', 'app/ndis_workspace.py'),
    ('Documentation, accessible data values and exports', 'app/ndis_reference_views.py'),
    ('Community evidence and comparison rules', 'app/ndis_community.py'),
    ('Printable and plain-text briefs', 'app/ndis_brief_format.py'),
    ('Responsive controls and keyboard chart scrolling', 'app/ndis_canvas_behavior.py'),
    ('Measures, benchmarks and graphs', 'app/ndis_explorer.py'),
    ('Projection models and chronological evaluation', 'app/ndis_projection.py'),
    ('Service definitions, item mappings and panel build', 'src/build_support_panel.py'),
    ('Canonical data and population matching', 'src/update_ndis_master.py'),
    ('Population composition and remoteness validation', 'src/ndis_remoteness.py'),
    ('Official service-area export normalisation', 'src/explore_support_source.py'),
    ('Atlas, reconciliation and source checks', 'app/ndis_atlas_app.py'),
    ('Geographic rendering and click-through', 'app/gm_map.py'),
    ('Good Measure page layout and typography', 'app/gm_atlas.css'),
    ('Chart and map colours', 'app/ndis_palette.py'),
    ('Evidence rules for analytical key findings', 'app/ndis_findings.py'),
)


def source_inventory(root: Path):
    root = root.resolve()
    candidates = {root / name for name in ROOT_FILES if (root / name).is_file()}
    for directory in SOURCE_DIRS:
        start = root / directory
        if not start.is_dir():
            continue
        for parent, dirs, names in os.walk(start, followlinks=False):
            dirs[:] = [name for name in dirs if name not in SKIP_DIRS
                       and not name.startswith(('.', 'pytest-', 'tmp'))
                       and not (Path(parent) / name).is_symlink()]
            for name in names:
                path = Path(parent) / name
                if (path.suffix.lower() in SOURCE_SUFFIXES and not name.startswith('.')
                        and 'secret' not in name.casefold() and not path.is_symlink()):
                    candidates.add(path)
    entries = []
    for path in sorted(candidates):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            continue
        payload = path.read_bytes()
        entries.append({'path': path.relative_to(root).as_posix(), 'size_bytes': len(payload),
                        'sha256': sha256(payload).hexdigest(), 'data': payload})
    return entries


def source_bundle(entries):
    manifest = [{key: entry[key] for key in ('path', 'size_bytes', 'sha256')} for entry in entries]
    signature = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    output = BytesIO()
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as archive:
        for entry in entries:
            archive.writestr(entry['path'], entry['data'])
        archive.writestr('source_manifest.json', json.dumps({
            'snapshot_sha256': signature, 'files': manifest,
            'scope': 'Working application, pipeline, analysis, scripts, tests, notebooks, documentation and dependency/configuration files.',
            'inputs': 'Download published datasets from Data. Source receipts identify retained raw inputs, which are not part of this code bundle.',
        }, indent=2))
    return output.getvalue(), signature


def render_code_and_maths(root: Path):
    st.subheader('Code repository')
    st.write('Browse the working source used by this app, or download the code, mathematical definitions and file hashes together.')
    entries = source_inventory(root)
    files = {entry['path']: entry for entry in entries}
    bundle, signature = source_bundle(entries)
    st.caption(f'{len(entries):,} source, documentation and configuration files. Working-source snapshot: {signature[:16]}.')
    st.download_button('Download all code and maths (.zip)', bundle,
                       file_name='ndis_atlas_code_and_maths.zip', mime='application/zip', on_click='ignore')
    with st.expander('Where the current calculations are implemented'):
        st.dataframe(pd.DataFrame(ACTIVE_FILES, columns=['Responsibility', 'Source file']),
                     hide_index=True, width='stretch')
        st.caption('The bundle also retains earlier scripts and authoring experiments. The files above define the active seven-page atlas.')
    names = sorted(files)
    default = 'app/ndis_explorer.py' if 'app/ndis_explorer.py' in files else names[0]
    if st.session_state.get('repro_source_file') not in files:
        st.session_state['repro_source_file'] = default
    selected = st.selectbox('Source file', names, key='repro_source_file')
    entry = files[selected]
    suffix = Path(selected).suffix.lower()
    language = {'.py': 'python', '.ps1': 'powershell', '.sh': 'bash', '.ipynb': 'json',
                '.md': 'markdown', '.txt': 'text', '.js': 'javascript', '.ts': 'typescript',
                '.tsx': 'typescript', '.jsx': 'javascript', '.r': 'r',
                '.yml': 'yaml', '.yaml': 'yaml'}.get(suffix, suffix.lstrip('.') or 'text')
    st.caption(f"{entry['size_bytes']:,} bytes · SHA-256 {entry['sha256']}")
    with st.expander('Read selected source file'):
        st.code(entry['data'].decode('utf-8-sig', errors='replace'), language=language,
                line_numbers=True, height=500)
    st.download_button('Download selected source file', entry['data'], file_name=Path(selected).name,
                       mime='text/plain', key='repro_download_source', on_click='ignore')
    with st.expander('Complete code manifest'):
        st.dataframe(pd.DataFrame([{key: item[key] for key in ('path', 'size_bytes', 'sha256')}
                                   for item in entries]), hide_index=True, width='stretch', height=300)
    st.subheader('Mathematical definitions')
    maths = (root / 'docs/calculations.md').read_text(encoding='utf-8')
    sections = {}
    for part in maths.split('\n## ')[1:]:
        title, body = part.split('\n', 1)
        sections[title] = body
    topic = st.selectbox('Mathematics topic', list(sections), key='repro_maths_topic')
    st.markdown(sections[topic])
    st.download_button('Download all equations (.md)', maths.encode(), file_name='ndis_atlas_calculations.md',
                       mime='text/markdown', on_click='ignore')
    st.divider()
