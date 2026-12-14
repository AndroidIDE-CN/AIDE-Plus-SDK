"""Command-line helpers for AIDE-Plus-SDK."""
import argparse
import json
from pathlib import Path

from .archive import create, sha256, unpack
from .elf import check_tree
from .index import generate, validate_index
from .upstream import get_official_package


def main():
    parser = argparse.ArgumentParser(prog='python -m packager')
    sub = parser.add_subparsers(dest='cmd', required=True)

    archive = sub.add_parser('archive', help='create a reproducible tar.xz')
    archive.add_argument('source')
    archive.add_argument('output')
    archive.add_argument('--root', required=True)

    index = sub.add_parser('index', help='regenerate index.json from public releases')
    index.add_argument('--out', default='index.json')
    index.add_argument('--repo')

    check = sub.add_parser('check-index', help='validate index schema and entries')
    check.add_argument('path', nargs='?', default='index.json')

    verify = sub.add_parser('verify', help='check archive SHA-256 or extract it safely')
    verify.add_argument('archive')
    verify.add_argument('--sha256')
    verify.add_argument('--unpack')

    upstream = sub.add_parser('upstream', help='show official package metadata')
    upstream.add_argument('kind', choices=['build-tools', 'platform-tools'])
    upstream.add_argument('version', nargs='?')
    upstream.add_argument('--xml')

    elf = sub.add_parser('check-elf', help='check every ELF in an unpacked package')
    elf.add_argument('path')
    elf.add_argument('--min-api', type=int, default=28)
    elf.add_argument('--sysroot', required=True)

    args = parser.parse_args()
    if args.cmd == 'archive':
        print(json.dumps(create(args.source, args.output, args.root)))
    elif args.cmd == 'index':
        packages = generate(args.out, repo=args.repo) if args.repo else generate(args.out)
        print('packages:', len(packages))
    elif args.cmd == 'check-index':
        data = json.loads(Path(args.path).read_text(encoding='utf-8'))
        validate_index(data)
        print('index valid:', len(data['packages']), 'packages')
    elif args.cmd == 'verify':
        actual = sha256(args.archive)
        print(actual)
        if args.sha256 and actual != args.sha256:
            return 1
        if args.unpack:
            unpack(args.archive, args.unpack)
    elif args.cmd == 'upstream':
        print(json.dumps(get_official_package(args.kind, args.version, args.xml), indent=2))
    else:
        report = check_tree(args.path, args.min_api, args.sysroot)
        print('ELF objects valid:', len(report))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
