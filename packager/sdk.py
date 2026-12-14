"""Install checksum-verified Google SDK build inputs for AOSP cross builds."""
import argparse
import os
import re
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from . import require
from .upstream import download_official, get_archive_package, get_official_package, verify_official_package


def _extract(archive_path, destination, select=None):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        roots = {PurePosixPath(name).parts[0] for name in archive.namelist() if name and not name.endswith('/')}
        require(len(roots) == 1, 'SDK archive must have one top-level directory')
        root = next(iter(roots))
        for info in archive.infolist():
            if info.is_dir():
                continue
            relative = PurePosixPath(info.filename)
            require('\\' not in info.filename and ':' not in info.filename and not relative.is_absolute()
                    and all(part not in ('', '.', '..') for part in relative.parts),
                    f'unsafe SDK archive path: {info.filename}')
            mode = (info.external_attr >> 16) & 0xFFFF
            if select is not None and not select(PurePosixPath(*relative.parts[1:])):
                continue
            output = destination.joinpath(*relative.parts[1:])
            require(relative.parts[0] == root and len(relative.parts) > 1, 'unexpected SDK archive root')
            require(output.resolve().is_relative_to(destination.resolve()), 'SDK entry outside root')
            output.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                link = os.fsdecode(archive.read(info))
                require(not os.path.isabs(link) and (output.parent / link).resolve().is_relative_to(
                    destination.resolve()), 'unsafe SDK symlink')
                output.symlink_to(link)
                continue
            with archive.open(info) as src, output.open('xb') as dst:
                shutil.copyfileobj(src, dst)
            executable_mode = mode & 0o777
            if executable_mode:
                output.chmod(executable_mode)


def _fetch(package, cache):
    cache = Path(cache)
    archive = cache / package['filename']
    if not archive.exists():
        download_official(package['url'], archive, package['sha1'], package['size'])
    return verify_official_package(archive, package)


def install_ndk(revision, sdk_root, cache):
    package = get_official_package('ndk', revision)
    archive = _fetch(package, cache)
    target = Path(sdk_root) / 'ndk' / revision
    _extract(archive, target)
    properties = target / 'source.properties'
    content = properties.read_text(encoding='utf-8')
    actual = re.search(r'^Pkg\.Revision\s*=\s*([^\s#]+)', content, re.M)
    require(actual is not None and actual.group(1) == revision, 'downloaded NDK source.properties mismatch')
    return target


def install_build_tools(version, sdk_root, cache):
    package = get_official_package('build-tools', version)
    archive = _fetch(package, cache)
    target = Path(sdk_root) / 'build-tools' / version
    def selected(path):
        name = path.as_posix()
        return name in {'d8', 'lib/d8.jar', 'source.properties'}
    _extract(archive, target, selected)
    actual = re.search(r'^Pkg\.Revision\s*=\s*([^\s#]+)',
                       (target / 'source.properties').read_text(encoding='utf-8'), re.M)
    require(actual is not None and actual.group(1) == version, 'downloaded build-tools version mismatch')
    require((target / 'd8').is_file() and (target / 'lib/d8.jar').is_file(), 'D8 payload is incomplete')
    return target


def install_platform(api, sdk_root, cache):
    path = f'platforms;android-{api}'
    package = get_archive_package(path)
    archive = _fetch(package, cache)
    target = Path(sdk_root) / 'platforms' / f'android-{api}'
    _extract(archive, target, lambda member: member.name == 'android.jar')
    require((target / 'android.jar').is_file(), 'Android platform archive has no android.jar')
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--cache', required=True)
    parser.add_argument('--ndk', default='29.0.14206865')
    parser.add_argument('--build-tools', default='35.0.1')
    parser.add_argument('--api', type=int, default=35)
    args = parser.parse_args()
    root = Path(args.root)
    print('ANDROID_NDK_HOME=' + str(install_ndk(args.ndk, root, args.cache)))
    print('ANDROID_BUILD_TOOLS=' + str(install_build_tools(args.build_tools, root, args.cache)))
    print('ANDROID_PLATFORM=' + str(install_platform(args.api, root, args.cache)))


if __name__ == '__main__':
    main()
