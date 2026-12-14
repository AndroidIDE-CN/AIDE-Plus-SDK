"""Plan a bounded release batch against stable SDK metadata and GitHub state."""
import argparse
import json
import re
import subprocess
import sys

from . import CONFIG, REPO
from .index import releases
from .upstream import repository_packages

WORKFLOW_TITLE = re.compile(r'^SDK ((?:build|platform)-tools-[0-9]+\.[0-9]+\.[0-9]+)$')


def previous_runs():
    out = subprocess.check_output([
        'gh', 'run', 'list', '--repo', REPO, '--workflow', 'release.yml', '--limit', '100',
        '--json', 'displayTitle,status,conclusion',
    ], text=True)
    blocked = set()
    for run in json.loads(out):
        match = WORKFLOW_TITLE.fullmatch(run['displayTitle'])
        if match and run['conclusion'] != 'success':
            blocked.add(match[1])
    return blocked


def plan(official, published, blocked, limit):
    available = {(kind, version) for kind, _, version in official}
    candidates = {(kind, version) for kind, key in (
        ('build-tools', 'buildTools'), ('platform-tools', 'platformTools')) for version in CONFIG[key]}
    for kind in ('build-tools', 'platform-tools'):
        versions = [version for group, version in available if group == kind]
        if versions:
            candidates.add((kind, max(versions, key=version_key)))

    selected, skipped = [], {}
    for kind, version in sorted(candidates, key=lambda item: (item[0], version_key(item[1])), reverse=True):
        tag = f'{kind}-{version}'
        if tag in published:
            continue
        mapping = CONFIG['buildTools' if kind == 'build-tools' else 'platformTools'].get(version)
        if tag in CONFIG['hold']:
            skipped[tag] = CONFIG['hold'][tag]
        elif not mapping or mapping['template'] != version:
            skipped[tag] = 'Exact AOSP source mapping not verified'
        elif kind == 'build-tools' and (kind, version) not in available:
            skipped[tag] = 'Not in the stable Google SDK catalog'
        elif tag in blocked:
            skipped[tag] = 'Release already running or previously failed; retry manually after fixing'
        else:
            selected.append({'kind': kind, 'version': version})
    return {'include': selected[:limit]}, skipped


def version_key(version):
    return tuple(map(int, version.split('.')))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    data = releases()
    published = {r['tagName'] for r in data if not r['isDraft'] and not r['isPrerelease'] and
                 any(a['name'] == r['tagName'] + '-aarch64-linux-android.tar.xz' for a in r['assets'])}
    matrix, skipped = plan(repository_packages(), published, previous_runs(), args.limit)
    for tag, why in sorted(skipped.items()):
        print(f'Skip {tag}: {why}', file=sys.stderr)
    print(json.dumps(matrix, separators=(',', ':')))


if __name__ == '__main__':
    main()
