#!/usr/bin/env python3
"""Publish a manually reviewed pilot MSI to an isolated static web directory.
Does not sign, install, execute, restart services or change Nginx configuration.
"""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from datetime import datetime, timezone
import vspatch

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('msi', type=Path)
p.add_argument('--build', required=True, type=int)
p.add_argument('--sha256', required=True, help='Expected SHA256 from reviewed GitHub Actions output')
p.add_argument('--commit', required=True, help='Full Git commit used for the build')
p.add_argument('--base-build', type=int, help='Optional previous MSI in the publication directory')
p.add_argument('--root', type=Path, default=Path('/var/www/viewscreen-updates/v2'))
a = p.parse_args()
if a.build < 5 or not re.fullmatch(r'[0-9a-fA-F]{64}', a.sha256) or not re.fullmatch(r'[0-9a-fA-F]{40}', a.commit):
    p.error('Invalid build, SHA256 or commit')
name = f'viewScreen-Setup-2.0.0-piloto-r{a.build}-x64.msi'
if a.msi.name != name or not a.msi.is_file():
    p.error(f'Expected existing MSI {name}')
root = a.root.resolve()
root.mkdir(parents=True, exist_ok=True)
manifest_path = root / 'manifest.json'
if manifest_path.exists():
    old = json.loads(manifest_path.read_text(encoding='utf-8'))
    if a.build <= old['build']:
        p.error('Build must be newer than the published build')
if (root / name).exists():
    p.error('This immutable release file already exists')
with tempfile.TemporaryDirectory(prefix='.staging-', dir=root) as t:
    stage = Path(t)
    target = stage / name
    shutil.copyfile(a.msi, target)
    digest = hashlib.sha256()
    with target.open('rb') as f:
        if f.read(8) != bytes.fromhex('d0cf11e0a1b11ae1'):
            p.error('File does not have the MSI compound document header')
        f.seek(0)
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    sha = digest.hexdigest()
    if sha != a.sha256.lower():
        p.error('SHA256 mismatch; publication cancelled')
    source = 'https://github.com/willbritto/rustdesk2/tree/' + a.commit.lower()
    manifest = {'build': a.build, 'version': f'2.0.0-r{a.build}', 'channel': 'pilot', 'filename': name, 'size': target.stat().st_size, 'sha256': sha, 'source': source, 'published_at': datetime.now(timezone.utc).isoformat()}
    patch_path = None
    if a.base_build is not None:
        if not 5 <= a.base_build < a.build:
            p.error('Invalid base build')
        base_path = root / f'viewScreen-Setup-2.0.0-piloto-r{a.base_build}-x64.msi'
        base = vspatch.read(base_path)
        new = vspatch.read(target)
        delta = vspatch.make(base, new)
        if vspatch.apply(base, delta) != new:
            raise ValueError('Delta roundtrip failed')
        if len(delta) < len(new) * .85:
            patch_name = f'viewScreen-r{a.base_build}-to-r{a.build}.vspatch'
            if (root / patch_name).exists(): p.error('Delta already exists')
            patch_path = stage / patch_name
            patch_path.write_bytes(delta)
            patch_path.chmod(0o644)
            manifest['delta'] = dict(base_build=a.base_build, base_sha256=vspatch.sha(base),
                                     filename=patch_name, size=len(delta), sha256=vspatch.sha(delta),
                                     target_sha256=sha)
        else:
            print('Full MSI preferred; delta savings below 15%.')
    (stage / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    (stage / 'index.html').write_text(f'''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>viewScreen | Versões piloto</title><style>body{{font:16px system-ui;background:#101d2a;color:#e8f1f6;margin:0;padding:40px 20px}}main{{max-width:760px;margin:auto;background:#1b3040;border-radius:16px;padding:30px}}a{{color:#61e4d5}}code{{overflow-wrap:anywhere}}h1{{color:#61e4d5}}small{{color:#b8c7d0}}</style><main><h1>viewScreen Professional</h1><p>Central de versões piloto · Windows x64</p><h2>Versão 2.0.0 R{a.build}</h2><p>Somente para teste autorizado. Este pacote pode não estar assinado digitalmente. Não use em produção nem ignore avisos de segurança. Não há instalação automática.</p><p><a href="{html.escape(name)}">Baixar MSI de teste</a></p><p>Tamanho: {manifest['size']:,} bytes</p><p>SHA-256: <code>{sha}</code></p><p><a href="{source}">Código-fonte correspondente (AGPL)</a> · <a href="manifest.json">Manifesto</a></p></main></html>''', encoding='utf-8')
    for path in (target, stage / 'index.html', stage / 'manifest.json'):
        path.chmod(0o644)
    os.replace(target, root / name)
    os.replace(stage / 'index.html', root / 'index.html')
    if patch_path is not None:
        os.replace(patch_path, root / patch_path.name)
    os.replace(stage / 'manifest.json', manifest_path)
print(f'Pilot R{a.build} published locally at {root}; sha256={sha}')
