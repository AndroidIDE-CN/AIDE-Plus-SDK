"""Create release notes and machine metadata from one verified build."""
import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess

from . import CONFIG, REPO, require
from .archive import sha256
from .upstream import get_official_package


def expanded_size(root):
    return sum(path.stat().st_size for path in Path(root).rglob('*') if path.is_file())


def create(kind, version, archive, package_root, source_lock, output, packager=None, build_date=None):
    mappings = CONFIG['buildTools' if kind == 'build-tools' else 'platformTools']
    mapping = mappings[version]
    lock = json.loads(Path(source_lock).read_text(encoding='utf-8'))
    require(lock['tag'] == mapping['tag'] and mapping['template'] == version,
            'source lock or template does not match component')
    lock_path = Path(output) / f'sources-lock-{kind}-{version}.json'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    lock_digest = sha256(lock_path)

    source_tag = mapping['tag']
    source = f'AOSP {source_tag}; project commits are pinned in the release source lock'
    upstream = {
        'url': 'https://android.googlesource.com/platform/manifest',
        'tag': source_tag,
        'sourceLock': {
            'url': f'https://github.com/{REPO}/releases/download/{kind}-{version}/{lock_path.name}',
            'sha256': lock_digest,
        },
    }
    if kind == 'build-tools':
        google = get_official_package(kind, version)
        upstream['googleJava'] = {'url': google['url'], 'sha1': google['sha1'], 'size': google['size']}
        companions = mapping['companions']
    else:
        companions = []

    build = {
        'packager': packager or os.environ.get('GITHUB_SHA') or subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], text=True).strip(),
        'date': build_date or datetime.datetime.now(datetime.timezone.utc).date().isoformat(),
    }
    package = {
        'kind': kind,
        'version': version,
        'companions': companions,
        'expandedSize': expanded_size(package_root),
        'source': source,
        'upstream': upstream,
    }
    metadata = {'package': package, 'build': build, 'sha256': sha256(archive),
                'size': Path(archive).stat().st_size, 'repository': REPO}
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / 'release-metadata.json'
    manifest.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    notes = out / 'release-notes.md'
    notes.write_text(
        f'# {kind} {version}\n\n'
        f'- 来源：{source}\n'
        f'- 打包提交：`{build["packager"]}`，日期：{build["date"]} UTC\n'
        f'- 文件：{Path(archive).name}\n'
        f'- SHA-256：`{metadata["sha256"]}`\n'
        f'- 大小：{metadata["size"]} bytes\n'
        f'- 安装位置：`android-sdk/{"build-tools/" + version if kind == "build-tools" else "platform-tools"}`\n'
        f'- 工具链最低 API：28\n\n'
        f'<!-- aide-plus-sdk: {json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))} -->\n',
        encoding='utf-8')
    print(json.dumps({'manifest': str(manifest), 'notes': str(notes), 'sourceLock': str(lock_path)}, indent=2))
    return metadata


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kind', choices=['build-tools', 'platform-tools'], required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--archive', required=True)
    parser.add_argument('--package-root', required=True)
    parser.add_argument('--source-lock', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    create(args.kind, args.version, args.archive, args.package_root, args.source_lock, args.out)


if __name__ == '__main__':
    main()
