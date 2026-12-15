"""Manually requested stable catalog minus published, deferred and exhausted packages."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import re
import sys

from . import CONFIG, ROOT, require
from .index import releases
from .sources import HISTORY, history, page, version_key
from .upstream import repository_packages

MAX_ATTEMPTS = 3


def platform_versions(official):
    versions = {v for kind, _, v in official if kind == 'platform-tools'}
    require(versions, 'missing channel-0 platform-tools')
    return versions | history(page(HISTORY), max(versions, key=version_key))


def plan(official, published, failures, limit, historical=(), now=None, retry_failed=False):
    now = now or datetime.now(timezone.utc)
    candidates = set()
    platforms = set(historical)
    for kind, _, version in official:
        if kind == 'build-tools' and version_key(version)[0] >= CONFIG['minBuildTools']:
            candidates.add((kind, version))
        elif kind == 'platform-tools':
            platforms.add(version)
    latest = {version_key(v)[0]: v for v in sorted(platforms, key=version_key)}
    candidates.update(('platform-tools', v) for v in latest.values())
    selected, skipped = [], {}
    for kind, version in sorted(candidates, key=lambda x: (version_key(x[1]), x[0]), reverse=True):
        tag = f'{kind}-{version}'
        failed = failures.get(tag)
        if tag in published:
            continue
        if tag in CONFIG['skip']:
            skipped[tag] = CONFIG['skip'][tag]
        elif failed and failed['attempts'] >= MAX_ATTEMPTS and not retry_failed:
            skipped[tag] = 'manual intervention: ' + failed['run']
        elif failed and not retry_failed and now < datetime.fromisoformat(failed['date']) + timedelta(days=1):
            skipped[tag] = 'retry after 24h: ' + failed['run']
        else:
            selected.append({'kind': kind, 'version': version})
    return {'include': selected[:limit]}, skipped


def select_only(matrix, package_ids):
    if not package_ids:
        return matrix
    requested = set(package_ids.split(','))
    require(all(re.fullmatch(r'(?:build-tools|platform-tools)-\d+\.\d+\.\d+', tag) for tag in requested),
            'invalid --only package IDs')
    eligible = {f"{item['kind']}-{item['version']}" for item in matrix['include']}
    require(requested <= eligible,
            'requested packages are not pending: ' + ', '.join(sorted(requested - eligible)))
    return {'include': [item for item in matrix['include']
                        if f"{item['kind']}-{item['version']}" in requested]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, choices=range(1, 65), default=6)
    parser.add_argument('--through', type=int, default=0, help='only backfill build-tools through this major')
    parser.add_argument('--only', help='comma-separated package IDs to select from the pending catalog')
    parser.add_argument('--retry-failed', action='store_true',
                        help='manually retry failures without waiting or resetting their attempt history')
    args = parser.parse_args()
    data = releases()
    published = {r['tagName'] for r in data if not r['isDraft'] and not r['isPrerelease'] and
                 any(a['name'] == r['tagName'] + '-aarch64-linux-android.tar.xz' for a in r['assets'])}
    failures = json.loads((ROOT / 'failed.json').read_text(encoding='utf-8'))
    official = repository_packages()
    if args.through:
        official = {k: p for k, p in official.items() if k[0] == 'build-tools' and version_key(k[2])[0] <= args.through}
    matrix, skipped = plan(official, published, failures, args.limit,
                           () if args.through else platform_versions(official), retry_failed=args.retry_failed)
    matrix = select_only(matrix, args.only)
    for tag, why in sorted(skipped.items()):
        print(f'Skip {tag}: {why}', file=sys.stderr)
    print(json.dumps(matrix, separators=(',', ':')))


if __name__ == '__main__':
    main()
