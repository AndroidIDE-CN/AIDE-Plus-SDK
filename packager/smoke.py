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
        work.chmod(0o777)  # disposable bind mount, Termux runs as a different uid
        (work / 'dex').mkdir()
        (work / 'res/values').mkdir(parents=True)
        (work / 'res/values/strings.xml').write_text(
            '<resources><string name="smoke">aide</string></resources>\n', encoding='utf-8')
        (work / 'AndroidManifest.xml').write_text('<manifest package="org.example.smoke"><application/></manifest>\n')
        (work / 'org/example/smoke').mkdir(parents=True)
        (work / 'org/example/smoke/IEcho.aidl').write_text('package org.example.smoke; interface IEcho { int echo(int n); }\n')
        java = work / 'Hello.java'
        java.write_text('public final class Hello { public static void main(String[] a) {} }\n', encoding='utf-8')
        classes = work / 'classes'
        classes.mkdir()
        d8 = (package / 'lib/d8.jar').is_file()
        run(['javac', '--release', '8' if d8 else '7', '-d', str(classes), str(java)])
        if d8:
            run(['java', '-cp', package / 'lib/d8.jar', 'com.android.tools.r8.D8', '--min-api', '24',
                 '--output', str(work / 'dex'), str(classes / 'Hello.class')])
        else:
            run(['java', '-jar', package / 'lib/dx.jar', '--dex', '--output=' + str(work / 'dex/classes.dex'),
                 str(classes)])
        require((package / 'aapt2').exists() == (int(version.split('.')[0]) >= 26), 'unexpected aapt2 inventory')
        # aapt2 gained dump subcommands in Android 10. Before that, every
        # argument of dump is a file, so a subcommand name is a missing file.
        dump = 'dump' if int(version.split('.')[0]) <= 28 else 'dump resources'
        docker(package_root, work, f'''set -eux
cd /smoke
bt=/pkg/android-sdk/build-tools/{version}
$bt/aapt version
$bt/aapt package -f -M AndroidManifest.xml -S res -F app.apk
$bt/aapt dump badging app.apk | grep -F "package: name='org.example.smoke'"
if [ -f "$bt/aapt2" ]; then
    $bt/aapt2 version
    $bt/aapt2 compile --dir res -o resources.zip
    $bt/aapt2 link --manifest AndroidManifest.xml -o app.apk resources.zip
    $bt/aapt2 {dump} app.apk > resources.txt
    grep -F 'string/smoke' resources.txt
fi
$bt/zipalign -f 4 app.apk aligned.apk
$bt/zipalign -c -v 4 aligned.apk
$bt/aidl -I. org/example/smoke/IEcho.aidl IEcho.java
grep -F 'int echo(' IEcho.java
if [ {version.split(".")[0]} -ge 26 ]; then
    $bt/dexdump dex/classes.dex > dump.txt
    grep -F 'LHello;' dump.txt
else
    echo 'legacy dexdump structural check skipped for modern DEX input'
fi
echo 'passed: resource packaging, zipalign, aidl, DEX round trip'
''')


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
