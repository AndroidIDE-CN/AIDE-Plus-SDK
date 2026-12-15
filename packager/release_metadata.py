"""Create release notes and machine metadata from one verified build."""
import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess

from . import ROOT, REPO, require
from .index import companion
from .archive import sha256
from .upstream import get_official_package


def expanded_size(root):
    return sum(path.stat().st_size for path in Path(root).rglob('*') if path.is_file())


def create(kind, version, archive, package_root, source_lock, output, packager=None, build_date=None):
    lock = json.loads(Path(source_lock).read_text(encoding='utf-8'))
    require(lock['kind'] == kind and lock['version'] == version and
            lock['template'].split('.')[0] == version.split('.')[0], 'source lock mismatch')
    installed = Path(package_root) / 'android-sdk' / kind
    if kind == 'build-tools':
        installed /= version
    require(json.loads((installed / 'aide-source.json').read_text(encoding='utf-8')) == lock,
            'packaged source lock differs from release lock')
    lock_path = Path(output) / f'sources-lock-{kind}-{version}.json'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    lock_digest = sha256(lock_path)

    source_tag = lock['tag']
    source = f"原生工具由 {source_tag} 构建（AOSP 模板 {lock['template']}）"
    upstream = {
        'url': 'https://android.googlesource.com/platform/manifest',
        'tag': source_tag,
        'template': lock['template'],
        'native': lock['native'],
        'sourceLock': {
            'url': f'https://github.com/{REPO}/releases/download/{kind}-{version}/{lock_path.name}',
            'sha256': lock_digest,
        },
    }
    if kind == 'build-tools':
        google = get_official_package(kind, version)
        upstream['googleJava'] = {'url': google['url'], 'sha1': google['sha1'], 'size': google['size']}
        require(google == lock['googleJava'], 'Google metadata mismatch')
        source += f'，Java 来自 Google {version}'
        companions = [companion(json.loads((ROOT / 'index.json').read_text(encoding='utf-8'))['packages'], version)]
        companion_version = companions[0].removeprefix('platform-tools-')
        if companion_version.split('.')[0] == version.split('.')[0]:
            companion_note = f'- 配套：`{companions[0]}`（索引中已发布的同大版本稳定版）\n'
        else:
            companion_note = f'- 配套：`{companions[0]}`（没有同大版本已发布条目，使用已发布的最新稳定版）\n'
    else:
        companions = []
        companion_note = ''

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
        f'- 原生工具：{", ".join(lock["native"])}\n'
        f'- 排除的宿主工具和文件见 sources-lock 的 `excluded` 字段。\n'
        f'- 打包提交：`{build["packager"]}`，日期：{build["date"]} UTC\n'
        f'- 文件：{Path(archive).name}\n'
        f'- SHA-256：`{metadata["sha256"]}`\n'
        f'- 大小：{metadata["size"]} bytes\n'
        f'- 安装位置：`android-sdk/{"build-tools/" + version if kind == "build-tools" else "platform-tools"}`\n'
        f'- 工具链最低 API：28\n\n'
        f'{companion_note}\n'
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
