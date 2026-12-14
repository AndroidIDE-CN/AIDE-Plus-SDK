import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from packager.archive import create, sha256, unpack
from packager.batch import plan
from packager.build import _audit_official_native_inventory, copy_tree
from packager.elf import dynamic_symbols
from packager.index import build_index, validate_index
from packager.upstream import get_official_package


class PackagerTest(unittest.TestCase):
    def test_batch_holds_unknown_and_failed_versions(self):
        official = {('build-tools', 'build-tools;99.0.0', '99.0.0'): {}}
        matrix, skipped = plan(official, {'platform-tools-35.0.2'}, {'platform-tools-37.0.0'}, 1)
        self.assertEqual(matrix['include'], [{'kind': 'platform-tools', 'version': '36.0.1'}])
        self.assertIn('build-tools-99.0.0', skipped)
        self.assertIn('platform-tools-37.0.0', skipped)
        self.assertNotIn('platform-tools-35.0.2', skipped)

    def test_archive_is_safe_and_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'src/a').mkdir(parents=True)
            (root / 'src/z').write_text('z')
            (root / 'src/a/x').write_bytes(b'x')
            first, second = root / 'one.tar.xz', root / 'two.tar.xz'
            create(root / 'src', first, 'pkg')
            create(root / 'src', second, 'pkg')
            self.assertEqual(sha256(first), sha256(second))
            unpack(first, root / 'out')
            self.assertEqual((root / 'out/pkg/a/x').read_bytes(), b'x')

    def test_archive_rejects_traversal_and_links(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / 'bad.tar'
            with tarfile.open(archive, 'w') as tar:
                info = tarfile.TarInfo('../escape')
                info.size = 1
                tar.addfile(info, io.BytesIO(b'x'))
            with self.assertRaises(ValueError):
                unpack(archive, Path(directory) / 'out')

            with tarfile.open(archive, 'w') as tar:
                info = tarfile.TarInfo('pkg/link')
                info.type = tarfile.SYMTYPE
                info.linkname = '/tmp/outside'
                tar.addfile(info)
            with self.assertRaises(ValueError):
                unpack(archive, Path(directory) / 'out')

    def test_repository_xml_selects_stable_linux_archive(self):
        xml = '''<sdk-repository>
          <remotePackage path="build-tools;37.0.0"><revision><major>37</major><minor>0</minor><micro>0</micro></revision>
            <archives><archive><host-os>linux</host-os><complete><size>12</size><checksum type="sha1">aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa</checksum><url>tools_linux.zip</url></complete></archive></archives>
          </remotePackage>
          <remotePackage path="build-tools;38.0.0-rc1"><revision><major>38</major><minor>0</minor><micro>0</micro><preview>1</preview></revision></remotePackage>
        </sdk-repository>'''
        package = get_official_package('build-tools', '37.0.0', xml)
        self.assertEqual(package['url'], 'https://dl.google.com/android/repository/tools_linux.zip')
        self.assertEqual(package['sha1'], 'a' * 40)
        self.assertEqual(package['size'], 12)
        preview = xml.replace('<revision>', '<channelRef ref="channel-2"/><revision>')
        with self.assertRaisesRegex(ValueError, 'no stable official'):
            get_official_package('build-tools', '37.0.0', preview)

    def test_build_tools_keep_java_and_rebuilt_native_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            native, output, official = root / 'native', root / 'out', root / 'official.zip'
            native.mkdir()
            for name in ('aapt', 'aapt2', 'aidl', 'zipalign', 'dexdump', 'split-select'):
                path = native / name
                path.write_bytes(b'\x7fELF' + ('rebuilt-' + name).encode())
                path.chmod(0o755)
            with zipfile.ZipFile(official, 'w') as archive:
                archive.writestr('android-37/source.properties', 'Pkg.Revision=37.0.0\n')
                for name in ('d8', 'apksigner', 'core-lambda-stubs.jar', 'NOTICE.txt', 'runtime.properties',
                             'lib/d8.jar', 'lib/apksigner.jar', 'lib64/libLLVM_android.so',
                             'aapt', 'aapt2', 'aidl', 'zipalign', 'dexdump', 'split-select'):
                    archive.writestr('android-37/' + name, b'official')
                legacy = zipfile.ZipInfo('android-37/bcc_compat')
                legacy.external_attr = 0o100755 << 16
                archive.writestr(legacy, b'\x7fELF')
            target = copy_tree(native, official, output, 'build-tools', '37.0.0')
            tools = target / 'android-sdk/build-tools/37.0.0'
            self.assertFalse((tools / 'bcc_compat').exists())
            self.assertEqual((tools / 'aapt2').read_bytes(), b'\x7fELFrebuilt-aapt2')
            self.assertEqual((tools / 'd8').read_bytes(), b'official')
            self.assertTrue((tools / 'lib/d8.jar').exists())
            self.assertFalse((tools / 'lib64/libLLVM_android.so').exists())

    def test_build_tools_inventory_blocks_unbuilt_native_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / 'official.zip'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                archive.writestr('android-37/source.properties', 'Pkg.Revision=37.0.0\n')
                info = zipfile.ZipInfo('android-37/unknown_tool')
                info.external_attr = (0o100755 << 16)
                archive.writestr(info, b'\x7fELF')
            with self.assertRaisesRegex(ValueError, 'unknown_tool'):
                _audit_official_native_inventory(archive_path)

    def test_index_schema_and_companion_relation(self):
        data = [{
            'tagName': 'build-tools-37.0.0', 'isDraft': False, 'isPrerelease': False,
            'body': '<!-- aide-plus-sdk: {"package":{"kind":"build-tools","version":"37.0.0","companions":["platform-tools-37.0.4"]},"build":{"packager":"abc","date":"2026-12-14"}} -->',
            'assets': [{'name': 'build-tools-37.0.0-aarch64-linux-android.tar.xz', 'size': 1,
                        'digest': 'sha256:' + '0' * 64}],
        }]
        result = build_index(data)
        self.assertEqual(result['packages'][0]['companions'], ['platform-tools-37.0.4'])
        self.assertEqual(result['packages'][0]['sha256'], '0' * 64)
        self.assertTrue(validate_index(result))

    def test_dynamic_symbol_parser(self):
        text = '''  1: 0000000000000000 0 FUNC GLOBAL DEFAULT UND open
          2: 0000000000000000 0 FUNC WEAK DEFAULT UND optional
          3: 0000000000001234 8 FUNC GLOBAL DEFAULT 12 close
'''
        undefined, defined = dynamic_symbols(text)
        self.assertEqual(undefined, {'open'})
        self.assertEqual(defined, {'close'})


if __name__ == '__main__':
    unittest.main()
