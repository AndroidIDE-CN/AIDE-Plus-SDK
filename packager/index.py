"""Generate and validate the release index consumed by AIDE+."""
import json
import re
import subprocess
from pathlib import Path

from . import REPO, require
from .sources import version_key

ASSET = re.compile(r'(build-tools|platform-tools)-([0-9]+\.[0-9]+\.[0-9]+)-aarch64-linux-android\.tar\.xz$')
META = re.compile(r'<!-- aide-plus-sdk: (\{.*?\}) -->', re.S)


def releases(repo=REPO):
    query = '.[] | {tagName: .tag_name, isDraft: .draft, isPrerelease: .prerelease, body: .body, assets: [.assets[] | {name: .name, size: .size, digest: .digest}]}'
    data = subprocess.check_output(
        ['gh', 'api', '--paginate', f'repos/{repo}/releases?per_page=100', '--jq', query], encoding='utf-8')
    return [json.loads(line) for line in data.splitlines() if line.strip()]


def _metadata(release):
    match = META.search(release.get('body') or '')
    return json.loads(match.group(1)) if match else {}


def companion(packages, version):
    platforms = [p for p in packages if p['kind'] == 'platform-tools' and not p['prerelease']]
    require(platforms, 'no published stable platform-tools companion')
    same = [p for p in platforms if version_key(p['version'])[0] == version_key(version)[0]]
    return max(same or platforms, key=lambda p: version_key(p['version']))['id']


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
                'companions': [],
            })
    for package in packages:
        if package['kind'] == 'build-tools':
            package['companions'] = [companion(packages, package['version'])]
            selected = package['companions'][0]
            package['source'] = re.sub(
                r'；没有同大版本已发布 platform-tools，配套使用已发布的最新稳定版 platform-tools-[0-9.]+$',
                '', package['source'])
            if version_key(selected.removeprefix('platform-tools-'))[0] != version_key(package['version'])[0]:
                package['source'] += f'；没有同大版本已发布 platform-tools，配套使用已发布的最新稳定版 {selected}'
    packages.sort(key=lambda package: (package['kind'], tuple(-int(part) for part in package['version'].split('.'))))
    return {'format': 1, 'repository': repo, 'packages': packages}


def validate_index(data):
    require(isinstance(data, dict) and type(data.get('format')) is int and data['format'] == 1 and
            data.get('repository') == REPO and isinstance(data.get('packages'), list), 'invalid SDK index')
    ids, versions, urls, stable = set(), set(), set(), set()
    prohibited = {'directoryName', 'nestedZip', 'repairTextLinks', 'ollvm'}
    for p in data['packages']:
        require(isinstance(p, dict) and not prohibited.intersection(p), 'invalid SDK package fields')
        kind, version = p.get('kind'), p.get('version')
        tag = f'{kind}-{version}'
        require(kind in ('build-tools', 'platform-tools') and isinstance(version, str) and
                re.fullmatch(r'[0-9]+(?:\.[0-9]+){2,3}(?:-(?:alpha|beta|rc)[0-9]+)?', version) and
                tag == p.get('id') == p.get('archiveRoot'), f'invalid identity: {tag}')
        url = p.get('url')
        require(url == f'https://github.com/{REPO}/releases/download/{tag}/{tag}-aarch64-linux-android.tar.xz',
                f'invalid URL: {tag}')
        require(tag not in ids and (kind, version) not in versions and url not in urls, f'duplicate: {tag}')
        ids.add(tag)
        versions.add((kind, version))
        urls.add(url)
        for key, low, high in [('minApi', 26, 28), ('size', 1, 2**31 - 1), ('expandedSize', 1, 16 * 2**30)]:
            require(type(p.get(key)) is int and low <= p[key] <= high, f'invalid {key}: {tag}')
        require(isinstance(p.get('sha256'), str) and re.fullmatch('[0-9a-f]{64}', p['sha256']),
                f'invalid SHA-256: {tag}')
        require(isinstance(p.get('prerelease'), bool), f'invalid prerelease: {tag}')
        upstream, build = p.get('upstream'), p.get('build')
        require(isinstance(upstream, dict) and isinstance(upstream.get('url'), str) and
                re.fullmatch(r'https://[^\s/]+(?:/\S*)?', upstream['url']), f'invalid upstream: {tag}')
        require(isinstance(build, dict) and all(isinstance(x, str) and x.strip() for x in
                (p.get('label'), p.get('source'), build.get('packager'), build.get('date'))),
                f'invalid label, source or build: {tag}')
        if kind == 'platform-tools':
            require(p.get('companions') == [], f'invalid platform companions: {tag}')
            if not p['prerelease']:
                stable.add(tag)
    for p in data['packages']:
        if p['kind'] == 'build-tools':
            refs = p.get('companions')
            require(isinstance(refs, list) and len(refs) == 1 and isinstance(refs[0], str) and refs[0] in stable,
                    f'invalid companion: {p["id"]}')
    return True


def generate(out, repo=REPO, data=None):
    result = build_index(data if data is not None else releases(repo), repo)
    validate_index(result)
    Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result['packages']
