"""Assemble one AIDE+ SDK archive from AOSP and verified Google Java files."""
import argparse
import json
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from . import TOOLS, require, write_json
from .archive import create
from .upstream import aosp_source_properties, get_official_package, verify_official_package

JAVA_FILES = {'d8', 'apksigner', 'core-lambda-stubs.jar', 'NOTICE.txt', 'runtime.properties',
              'dx', 'mainDexClasses', 'mainDexClasses.rules', 'mainDexClassesNoAapt.rules'}

def java_payload(name):
    return name in JAVA_FILES or name.endswith('.jar') and not name.startswith('renderscript/')


BUILD_TOOLS_NATIVE = set(TOOLS['build-tools'])
# The AIDE+ core profile excludes RenderScript and its LLVM toolchain.
EXCLUDED_NATIVE = {'bcc_compat', 'llvm-rs-cc', 'lld', 'lld-bin/lld',
                   'aarch64-linux-android-ld', 'arm-linux-androideabi-ld', 'i686-linux-android-ld',
                   'mipsel-linux-android-ld', 'x86_64-linux-android-ld'}


def _zip_root(archive):
    matches = [name for name in archive.namelist() if name.endswith('/source.properties')]
    require(len(matches) == 1, 'official archive must have one source.properties')
    return matches[0].rsplit('/', 1)[0] + '/'


def _safe_relative(name):
    path = PurePosixPath(name)
    require('\\' not in name and ':' not in name and not path.is_absolute() and
            all(part not in ('', '.', '..') for part in path.parts),
            f'unsafe official archive member: {name}')
    return path


def _copy_official_java(archive_path, target, version):
    with zipfile.ZipFile(archive_path) as archive:
        prefix = _zip_root(archive)
        source_props = archive.read(prefix + 'source.properties').decode('utf-8')
        aosp_source_properties(source_props, version)
        copied = set()
        for info in archive.infolist():
            if not info.filename.startswith(prefix) or info.is_dir():
                continue
            rel = info.filename[len(prefix):]
            _safe_relative(rel)
            if not java_payload(rel):
                continue
            destination = target / Path(*PurePosixPath(rel).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            data = archive.read(info)
            require(not data.startswith(b'\x7fELF'), f'host ELF in Java payload: {rel}')
            destination.write_bytes(data)
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                destination.chmod(mode)
            copied.add(rel)
        major = int(version.split('.')[0])
        required = {'NOTICE.txt'}
        for launcher in ('dx', 'd8', 'apksigner'):
            if launcher in copied or f'lib/{launcher}.jar' in copied:
                required.update({launcher, f'lib/{launcher}.jar'})
        if major >= 28:
            required.update({'apksigner', 'lib/apksigner.jar', 'core-lambda-stubs.jar'})
        if major >= 29 or 'd8' in copied:
            required.update({'d8', 'lib/d8.jar'})
        else:
            required.update({'dx', 'lib/dx.jar'})
        require(required <= copied, f'official Java payload is incomplete: {sorted(required - copied)}')


def _audit_official_native_inventory(archive_path, version=None):
    """Reject any unexpected executable outside the documented core profile."""
    unresolved, excluded, native = [], set(), set()
    with zipfile.ZipFile(archive_path) as archive:
        prefix = _zip_root(archive)
        for info in archive.infolist():
            if info.is_dir() or not info.filename.startswith(prefix):
                continue
            relative = info.filename[len(prefix):]
            mode = (info.external_attr >> 16) & 0o777
            _safe_relative(relative)
            if relative in BUILD_TOOLS_NATIVE:
                if relative == 'aapt2' and version and int(version.split('.')[0]) < 26:
                    excluded.add(relative)
                else:
                    native.add(relative)
            elif relative in EXCLUDED_NATIVE or relative.startswith('renderscript/') or (
                    relative.endswith(('.so', '.so.1')) and ('/' not in relative or relative.startswith(('lib/', 'lib64/')))):
                excluded.add(relative)
            elif mode & 0o111 and not java_payload(relative):
                unresolved.append(relative)
    require(not unresolved,
            'official native inventory is not fully rebuilt from AOSP: ' + ', '.join(sorted(unresolved)))

    if version:
        required = {'aapt', 'aidl', 'zipalign', 'dexdump'}
        if int(version.split('.')[0]) >= 26:
            required.add('aapt2')
        require(required <= native, f'missing official tools: {sorted(required - native)}')
    return sorted(native), sorted(excluded)


def _copy_source_licenses(source_tree, target):
    if source_tree is None:
        return
    source_tree = Path(source_tree)
    destination = target / 'licenses' / 'aosp'
    names = {'LICENSE', 'LICENSE.txt', 'NOTICE', 'NOTICE.txt', 'COPYING'}
    for project in sorted(source_tree.iterdir()):
        if not project.is_dir() or project.name in {'build', 'target'}:
            continue
        for path in sorted(project.rglob('*')):
            if path.is_file() and path.name in names:
                rel = path.relative_to(project)
                out = destination / project.name / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, out)


def copy_tree(native, official, output, kind, version, source_tree=None, lock=None):
    require(kind in TOOLS, f'unsupported package kind: {kind}')
    root = Path(output) / f'{kind}-{version}'
    sdk = root / 'android-sdk'
    target = sdk / 'build-tools' / version if kind == 'build-tools' else sdk / 'platform-tools'
    target.mkdir(parents=True, exist_ok=True)

    expected = set(TOOLS[kind])
    if kind == 'build-tools':
        tools, excluded = _audit_official_native_inventory(official, version)
        expected = set(tools)
        _copy_official_java(official, target, version)

    if lock:
        require(lock['version'] == version and lock['kind'] == kind and set(lock['native']) == expected,
                'source lock does not describe this package')
        if kind == 'build-tools':
            require(lock['excluded'] == excluded, 'exclusions changed since native build')
        write_json(target / 'aide-source.json', lock)
    native_dir = Path(native)
    copied = set()
    for name in sorted(expected):
        source = native_dir / name
        require(source.is_file(), f'AOSP build did not produce official native tool {name}')
        with source.open('rb') as stream:
            require(stream.read(4) == b'\x7fELF', f'expected ELF for {name}')
        shutil.copy2(source, target / name)
        copied.add(name)
    require(copied == expected, 'native tool set mismatch')
    if kind == 'platform-tools':
        require(source_tree is not None, 'platform-tools package needs the checked-out AOSP source tree')
        config = Path(source_tree) / 'extras/ext4_utils/mke2fs.conf'
        if not config.is_file():
            # Android 7 only has e2fsprogs' own file, which mke2fs also embeds.
            config = Path(source_tree) / 'e2fsprogs/misc/mke2fs.conf.in'
        require(config.is_file(), f'AOSP mke2fs.conf is missing: {config}')
        shutil.copyfile(config, target / 'mke2fs.conf')
    _copy_source_licenses(source_tree, root)
    if source_tree and (license_file := Path(source_tree).parent / 'LICENSE.txt').is_file():
        shutil.copyfile(license_file, root / 'licenses/android-sdk-tools-LICENSE.txt')
    (target / 'source.properties').write_text(
        f'Pkg.UserSrc=false\nPkg.Revision={version}\n', encoding='utf-8', newline='\n')
    return root


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kind', choices=['build-tools', 'platform-tools'], required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--native', required=True)
    parser.add_argument('--official', help='verified Google build-tools Linux ZIP')
    parser.add_argument('--source-tree', help='checked out AOSP projects used to gather licenses')
    parser.add_argument('--source-lock', required=True)
    parser.add_argument('--out', default='out')
    args = parser.parse_args()

    lock = json.loads(Path(args.source_lock).read_text())
    official = None
    if args.kind == 'build-tools':
        package = get_official_package(args.kind, args.version)
        require(lock['googleJava'] == package, 'Google ZIP metadata changed')
        official = Path(args.official) if args.official else Path('downloads') / package['filename']
        if not official.exists():
            from .upstream import download_official
            download_official(package['url'], official, package['sha1'], package['size'])
        verify_official_package(official, package)

    with tempfile.TemporaryDirectory() as directory:
        root = copy_tree(args.native, official, directory, args.kind, args.version, args.source_tree, lock)
        archive = Path(args.out) / f'{args.kind}-{args.version}-aarch64-linux-android.tar.xz'
        print(create(root, archive, root.name))


if __name__ == '__main__':
    main()
