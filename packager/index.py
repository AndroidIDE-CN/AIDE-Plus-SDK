"""Generate and validate the release index consumed by AIDE+."""
import json
import re
import subprocess
from pathlib import Path

from . import CONFIG, REPO

ASSET = re.compile(r'(build-tools|platform-tools)-([0-9]+\.[0-9]+\.[0-9]+)-aarch64-linux-android\.tar\.xz$')
META = re.compile(r'<!-- aide-plus-sdk: (\{.*?\}) -->', re.S)


def releases(repo=REPO):
    query = '.[] | {tagName: .tag_name, isDraft: .draft, isPrerelease: .prerelease, body: .body, assets: [.assets[] | {name: .name, size: .size, digest: .digest}]}'
    data = subprocess.check_output(
        ['gh', 'api', '--paginate', f'repos/{repo}/releases?per_page=100', '--jq', query], text=True)
    return [json.loads(line) for line in data.splitlines() if line.strip()]


def _metadata(release):
    match = META.search(release.get('body') or '')
    return json.loads(match.group(1)) if match else {}


def _default_companions(kind, version):
    if kind == 'build-tools':
        mapping = CONFIG.get('buildTools', {}).get(version)
        return mapping['companions'] if mapping else []
    return []


def build_index(data, repo=REPO):
    packages = []
    for release in data:
        if release.get('isDraft'):
            continue
        meta = _metadata(release)
        for asset in release.get('assets', []):
            match = ASSET.fullmatch(asset.get('name', ''))
            if not match:
                continue
            kind, version = match.groups()
            digest = (asset.get('digest') or '').removeprefix('sha256:')
            if not re.fullmatch('[0-9a-f]{64}', digest):
                digest = meta.get('sha256', '')
            if not re.fullmatch('[0-9a-f]{64}', digest):
                raise ValueError(f'missing SHA-256 for {asset["name"]}')
            if asset.get('size', 0) > 2 * 1024 ** 3:
                raise ValueError(f'asset exceeds 2 GiB: {asset["name"]}')
            version_meta = meta.get('package', {})
            if version_meta and (version_meta.get('kind') != kind or version_meta.get('version') != version):
                raise ValueError(f'release metadata does not match {asset["name"]}')
            tag = release['tagName']
            if tag != f'{kind}-{version}' or meta.get('sha256', digest) != digest or meta.get('size', asset['size']) != asset['size']:
                raise ValueError(f'release tag, digest or size mismatch for {asset["name"]}')
            packages.append({
                'id': f'{kind}-{version}',
                'kind': kind,
                'version': version,
                'label': f'{kind.replace("-", " ").title()} {version}',
                'url': f'https://github.com/{repo}/releases/download/{tag}/{asset["name"]}',
                'sha256': digest,
                'size': int(asset.get('size', 0)),
                'archiveRoot': f'{kind}-{version}',
                'minApi': 28,
                'expandedSize': int(version_meta.get('expandedSize', 0)),
                'prerelease': bool(release.get('isPrerelease')),
                'source': version_meta.get('source', 'AOSP source build; Google Java payload retained for build-tools'),
                'upstream': version_meta.get('upstream', {}),
                'build': meta.get('build', {}),
                'companions': version_meta.get('companions', _default_companions(kind, version)),
            })
    packages.sort(key=lambda package: (package['kind'], tuple(-int(part) for part in package['version'].split('.'))))
    return {'format': 1, 'repository': repo, 'packages': packages}


def validate_index(data):
    if data.get('format') != 1 or data.get('repository') != REPO or not isinstance(data.get('packages'), list):
        raise ValueError('index format must be 1 with a packages array')
    ids = set()
    for package in data['packages']:
        required = {'id', 'kind', 'version', 'label', 'url', 'sha256', 'size', 'archiveRoot',
                    'minApi', 'expandedSize', 'prerelease', 'source', 'upstream', 'build', 'companions'}
        if not required <= package.keys():
            raise ValueError(f'missing package fields for {package.get("id")}: {sorted(required - package.keys())}')
        if package['kind'] not in {'build-tools', 'platform-tools'}:
            raise ValueError(f'invalid package kind: {package["kind"]}')
        tag = f'{package["kind"]}-{package["version"]}'
        if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', package['version']) or tag != package['id'] or tag != package['archiveRoot']:
            raise ValueError(f'invalid identity: {tag}')
        if package['url'] != f'https://github.com/{REPO}/releases/download/{tag}/{tag}-aarch64-linux-android.tar.xz':
            raise ValueError(f'invalid download URL for {tag}')
        if not 0 < package['size'] < 2**31 or not 26 <= package['minApi'] <= 28:
            raise ValueError(f'invalid size or API: {tag}')
        if package['id'] in ids:
            raise ValueError(f'duplicate package id: {package["id"]}')
        ids.add(package['id'])
        if not re.fullmatch('[0-9a-f]{64}', package['sha256']):
            raise ValueError(f'invalid SHA-256: {package["id"]}')
        if not isinstance(package['companions'], list) or not all(isinstance(x, str) for x in package['companions']):
            raise ValueError(f'invalid companions: {package["id"]}')
    return True


def generate(out, repo=REPO, data=None):
    result = build_index(data if data is not None else releases(repo), repo)
    validate_index(result)
    Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result['packages']
