"""Run Android PIE smoke tests in Termux's bionic userspace container."""
import argparse
import re
from pathlib import Path
import subprocess
import tempfile

from . import require

IMAGE = 'termux/termux-docker@sha256:79a8f193dbe58ff951313341e5951588183b3a48debc082395939fdf415f2f32'


def run(command):
    print('+', ' '.join(map(str, command)), flush=True)
    subprocess.run(command, check=True)


def docker(package_root, work, command):
    package_root = Path(package_root).resolve()
    work = Path(work).resolve()
    script = 'test -x /system/bin/linker64 && ' + command
    run(['docker', 'run', '--rm', '--platform=linux/arm64',
         '--network=none',
         '-v', f'{package_root}:/pkg:ro', '-v', f'{work}:/smoke',
         '--entrypoint', '/system/bin/sh', IMAGE, '-c', script])


def build_tools(package_root, version):
    package = Path(package_root) / 'android-sdk/build-tools' / version
    with tempfile.TemporaryDirectory(prefix='aide-sdk-smoke-') as directory:
        work = Path(directory)
        work.chmod(0o755)
        (work / 'dex').mkdir()
        for name in ('aapt', 'aapt2'):
            docker(package_root, work, f'/pkg/android-sdk/build-tools/{version}/{name} version')
        (work / 'res/values').mkdir(parents=True)
        (work / 'res/values/strings.xml').write_text(
            '<resources><string name="smoke">aide</string></resources>\n', encoding='utf-8')
        java = work / 'Hello.java'
        java.write_text('public final class Hello { public static void main(String[] a) {} }\n', encoding='utf-8')
        classes = work / 'classes'
        classes.mkdir()
        run(['javac', '--release', '8', '-d', str(classes), str(java)])
        run([str(package / 'd8'), '--min-api', '24', '--output', str(work / 'dex'),
             str(classes / 'Hello.class')])
        aapt2 = f'/pkg/android-sdk/build-tools/{version}/aapt2'
        dex = '/smoke/dex/classes.dex'
        docker(package_root, work, f'{aapt2} compile --dir /smoke/res -o /smoke/resources.zip && test -s /smoke/resources.zip')
        dexdump = f'/pkg/android-sdk/build-tools/{version}/dexdump'
        docker(package_root, work, f'{dexdump} {dex}')


def platform_tools(package_root, version):
    with tempfile.TemporaryDirectory(prefix='aide-sdk-smoke-') as directory:
        docker(package_root, directory, f'''set -eu
cd /pkg/android-sdk/platform-tools
./adb version
./fastboot --version
./adb version | grep -F '{version}'
./sqlite3 --version
test "$(./sqlite3 :memory: 'create table t(i); insert into t values (42); select i from t;')" = 42
echo 'sqlite round trip: 42'
''')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kind', choices=['build-tools', 'platform-tools'], required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--package-root', required=True)
    args = parser.parse_args()
    require(re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', args.version), 'invalid version')
    require(Path(args.package_root, 'android-sdk').is_dir(), 'package root must contain android-sdk/')
    run(['docker', 'pull', '--platform=linux/arm64', IMAGE])
    if args.kind == 'build-tools':
        build_tools(args.package_root, args.version)
    else:
        platform_tools(args.package_root, args.version)


if __name__ == '__main__':
    main()
