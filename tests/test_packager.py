import io
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from packager.failures import update
from packager.sources import nearest, nearest_project_tag, history, api_levels, revision
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from packager.archive import create, sha256, unpack
from packager.batch import plan, select_only
from packager.build import _audit_official_native_inventory, copy_tree
from packager.elf import dynamic_symbols
from packager.index import build_index, validate_index
from packager.native import (adapt_aapt2_flag_remover, adapt_aapt2_sources, adapt_dependency_layout,
                             adapt_host_protobuf, link_protobuf_abseil, omit_optional_project,
                             optional_project_reason,
                             patch_abseil_for_googletest,
                             prune_build_tools_optional_libraries, prune_missing_port_sources)
from packager.upstream import get_official_package


class PackagerTest(unittest.TestCase):
    def test_batch(self):
        official = {('build-tools', '', v): {} for v in ['20.0.0', '21.0.0', '35.0.1', '99.0.0']}
        matrix, skipped = plan(official, {'build-tools-35.0.1'}, {}, 3, ['28.0.0', '28.0.2'])
        self.assertEqual([p['version'] for p in matrix['include']], ['99.0.0', '28.0.2', '21.0.0'])
        self.assertEqual(skipped, {})

    def test_batch_only_selects_requested_pending_packages(self):
        matrix = {'include': [{'kind': 'build-tools', 'version': '33.0.3'},
                              {'kind': 'platform-tools', 'version': '32.0.0'}]}
        self.assertEqual(select_only(matrix, 'platform-tools-32.0.0'),
                         {'include': [{'kind': 'platform-tools', 'version': '32.0.0'}]})
        with self.assertRaisesRegex(ValueError, 'not pending'):
            select_only(matrix, 'build-tools-37.0.0')

    def test_failures(self):
        records = {}
        now = datetime.now(timezone.utc)
        official = {('build-tools', '', '35.0.1'): {}}
        for i in range(3):
            update(records, 'build-tools-35.0.1', str(i), 'missing dependency', now)
            self.assertFalse(plan(official, set(), records, 1, now=now)[0]['include'])
            self.assertEqual(plan(official, set(), records, 1, now=now, retry_failed=True)[0]['include'],
                             [{'kind': 'build-tools', 'version': '35.0.1'}])
            now += timedelta(days=1)
            self.assertEqual(bool(plan(official, set(), records, 1, now=now)[0]['include']), i < 2)
        update(records, 'build-tools-35.0.1', 'success', '', now)
        self.assertFalse(records)

    def test_nearest(self):
        choices = [{'tag': 'android-15.0.0_r' + r, 'template': v}
                   for r, v in [('2', '35.0.0'), ('10', '35.0.2'), ('31', '35.1.0')]]
        self.assertEqual(nearest('35.0.1', choices)['tag'], 'android-15.0.0_r10')
        with self.assertRaises(ValueError):
            nearest('36.0.0', choices)
        self.assertEqual(revision('Pkg.Revision=${PLATFORM_SDK_VERSION}.1.0', 36), '36.1.0')
        self.assertEqual(api_levels('<tr><td>L</td><td>12</td><td>API level 32</td><td>12.1</td></tr>'),
                         {(12, 1): 32})
        self.assertEqual(history('<h4>37.0.4</h4><h4>36.0.2 (Sep 2025)</h4>', '37.0.3'), {'36.0.2'})
        self.assertEqual(nearest_project_tag('android-11.0.0_r48',
                                             ['android-11.0.0_r1', 'android-11.0.0_r25']),
                         'android-11.0.0_r25')
        self.assertEqual(nearest_project_tag('platform-tools-29.0.6',
                                             ['platform-tools-29.0.5', 'platform-tools-30.0.0']),
                         'platform-tools-29.0.5')
        self.assertEqual(nearest_project_tag('platform-tools-33.0.3',
                                             ['android-13.0.0_r1', 'android-14.0.0_r1'],
                                             {(13, 0): 33, (14, 0): 34}),
                         'android-13.0.0_r1')
        self.assertEqual(nearest_project_tag('android-11.0.0_r48', []), 'android-11.0.0_r48')
        choice = {'tag': 'android-9.0.0_r61', 'template': '28.0.0 rc1'}
        self.assertEqual(nearest('28.0.2', [choice]), choice)

    def test_aapt2_flag_remover_is_added_for_both_source_layouts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            link = root / 'base/tools/aapt2/link'
            link.mkdir(parents=True)
            cmake = root / 'aapt2.cmake'
            anchor = '${SRC}/base/tools/aapt2/link/FeatureFlagsFilter.cpp'
            cmake.write_text(anchor + '\n')

            old = link / 'FlagDisabledResourceRemover.cpp'
            old.write_text('old source')
            self.assertEqual(adapt_aapt2_flag_remover(root, cmake), old.name)
            self.assertIn(old.name, cmake.read_text())

            new = link / 'FlagNotEnabledResourceRemover.cpp'
            new.write_text('new source')
            self.assertEqual(adapt_aapt2_flag_remover(root, cmake), new.name)
            self.assertIn(new.name, cmake.read_text())
            self.assertNotIn(old.name, cmake.read_text())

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

    def test_port_keeps_present_sources_and_generated_variables(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            (port / 'lib').mkdir()
            (port / 'src/project').mkdir(parents=True)
            (port / 'src/project/old.cpp').write_text('existing implementation')
            upstream = port / 'src/project/CMakeLists.txt'
            upstream.write_text('${SRC}/upstream-owned.cpp')
            cmake = port / 'lib/example.cmake'
            cmake.write_text('bison_target(Parser ${SRC}/project/parser.yy ${SRC}/project/parser.cpp)\n'
                             'flex_target(Scanner ${SRC}/project/scanner.ll ${SRC}/project/scanner.cpp)\n'
                             'add_library(example STATIC\n'
                             ' ${SRC}/project/old.cpp\n'
                             ' ${SRC}/project/new.cpp\n'
                             ' ${GENERATED_SOURCES}\n)\n')
            removed = prune_missing_port_sources(port)
            self.assertEqual(removed, [('lib/example.cmake', 'project/new.cpp')])
            self.assertIn('${SRC}/project/old.cpp', cmake.read_text())
            self.assertNotIn('${SRC}/project/new.cpp', cmake.read_text())
            self.assertIn('${GENERATED_SOURCES}', cmake.read_text())
            self.assertIn('bison_target(Parser ${SRC}/project/parser.yy ${SRC}/project/parser.cpp)', cmake.read_text())
            self.assertIn('flex_target(Scanner ${SRC}/project/scanner.ll ${SRC}/project/scanner.cpp)', cmake.read_text())
            self.assertEqual(upstream.read_text(), '${SRC}/upstream-owned.cpp')

    def test_dependency_layout_uses_legacy_source_entry_points(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            for path in ('pcre/dist2', 'lz4/contrib/cmake_unofficial'):
                cmake = port / 'src' / path / 'CMakeLists.txt'
                cmake.parent.mkdir(parents=True)
                cmake.touch()
            zopfli = port / 'src/zopfli/src/zopfli'
            zopfli.mkdir(parents=True)
            (zopfli / 'zopfli_lib.c').touch()
            root = port / 'CMakeLists.txt'
            root.write_text('add_subdirectory(src/pcre EXCLUDE_FROM_ALL)\n'
                            'add_subdirectory(src/lz4/build/cmake EXCLUDE_FROM_ALL)\n'
                            'add_subdirectory(src/zopfli EXCLUDE_FROM_ALL)\n')
            adapt_dependency_layout(port)
            text = root.read_text()
            self.assertIn('add_subdirectory(src/pcre/dist2 EXCLUDE_FROM_ALL)', text)
            self.assertIn('add_subdirectory(src/lz4/contrib/cmake_unofficial EXCLUDE_FROM_ALL)', text)
            self.assertIn('add_library(libzopfli STATIC ${AIDE_ZOPFLI_SOURCES})', text)
            legacy = port / 'without-compression'
            (legacy / 'src/pcre/dist2').mkdir(parents=True)
            (legacy / 'src/pcre/dist2/CMakeLists.txt').touch()
            zopfli = legacy / 'src/zopfli/src/zopfli'
            zopfli.mkdir(parents=True)
            (zopfli / 'zopfli_lib.c').touch()
            (legacy / 'CMakeLists.txt').write_text('add_subdirectory(src/pcre EXCLUDE_FROM_ALL)\n'
                                                  'add_subdirectory(src/lz4/build/cmake EXCLUDE_FROM_ALL)\n')
            adapt_dependency_layout(legacy, include_compression=False)

    def test_build_tools_drop_only_unavailable_compression_libraries(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            for filename in ('aapt.cmake', 'aapt2.cmake', 'split-select.cmake'):
                cmake = port / 'build-tools' / filename
                cmake.parent.mkdir(parents=True, exist_ok=True)
                cmake.write_text('target_link_libraries(tool\n'
                                 '    lz4_static\n'
                                 '    libzstd_static\n'
                                 '    libincfs\n'
                                 ')\n')
            prune_build_tools_optional_libraries(port)
            for filename in ('aapt.cmake', 'aapt2.cmake', 'split-select.cmake'):
                text = (port / 'build-tools' / filename).read_text()
                self.assertNotIn('lz4_static', text)
                self.assertNotIn('libzstd_static', text)
                self.assertIn('libincfs', text)

    def test_optional_source_dependencies_follow_sdk_api(self):
        self.assertIsNotNone(optional_project_reason('src/openscreen', 'platform-tools', 30, 0))
        self.assertIsNone(optional_project_reason('src/openscreen', 'platform-tools', 31, 0))
        self.assertIsNotNone(optional_project_reason('src/abseil-cpp', 'build-tools', 35, 35))
        self.assertIsNone(optional_project_reason('src/abseil-cpp', 'build-tools', 36, 36))
        self.assertIsNone(optional_project_reason('src/abseil-cpp', 'build-tools', 37, 37))
        self.assertIsNotNone(optional_project_reason('src/fmtlib', 'platform-tools', 30, 0))
        self.assertIsNotNone(optional_project_reason('src/zstd', 'platform-tools', 29, 0))
        self.assertIsNone(optional_project_reason('src/zstd', 'platform-tools', 30, 0))
        self.assertIsNotNone(optional_project_reason('src/brotli', 'platform-tools', 25, 0))

    def test_missing_optional_project_is_removed_from_cmake_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            (port / 'lib').mkdir()
            (port / 'platform-tools').mkdir()
            (port / 'CMakeLists.txt').write_text('add_subdirectory(src/openscreen EXCLUDE_FROM_ALL)\n'
                                                  'add_subdirectory(src/core EXCLUDE_FROM_ALL)\n')
            (port / 'lib/CMakeLists.txt').write_text('include(libopenscreen.cmake)\ninclude(libbase.cmake)\n')
            (port / 'platform-tools/adb.cmake').write_text('target_link_libraries(adb\n    libopenscreen\n)\n')
            omit_optional_project(port, 'openscreen')
            self.assertNotIn('openscreen', (port / 'CMakeLists.txt').read_text())
            self.assertNotIn('libopenscreen.cmake', (port / 'lib/CMakeLists.txt').read_text())
            self.assertNotIn('libopenscreen', (port / 'platform-tools/adb.cmake').read_text())

    def test_protobuf_does_not_link_a_missing_abseil_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)
            (src / 'protobuf/third_party/utf8_range').mkdir(parents=True)
            self.assertFalse(link_protobuf_abseil(src))
            self.assertFalse((src / 'protobuf/third_party/abseil-cpp').exists())

    def test_missing_abseil_config_is_not_patched_as_a_required_source(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)
            self.assertFalse(patch_abseil_for_googletest(src))
            config = src / 'abseil-cpp/CMakeLists.txt'
            config.parent.mkdir(parents=True)
            config.write_text('set(GTEST_ROOT /usr/src/googletest)\n')
            self.assertTrue(patch_abseil_for_googletest(src))
            self.assertIn('${CMAKE_SOURCE_DIR}/src/googletest', config.read_text())

    def test_host_protobuf_gets_legacy_comparator_and_javamicro_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            proto = Path(directory)
            java = proto / 'src/google/protobuf/compiler/java/java_file.cc'
            java.parent.mkdir(parents=True)
            java.write_text('bool operator ()(const FieldDescriptor* f1, const FieldDescriptor* f2) {\n')
            main = proto / 'src/google/protobuf/compiler/main.cc'
            main.parent.mkdir(parents=True, exist_ok=True)
            main.write_text('#include <google/protobuf/compiler/javamicro/javamicro_generator.h>\n')
            (proto / 'src/google/protobuf/compiler/javamicro').mkdir()
            (proto / 'src/google/protobuf/compiler/javamicro/javamicro_generator.cc').touch()
            cmake = proto / 'cmake/libprotoc.cmake'
            cmake.parent.mkdir()
            cmake.write_text('set(libprotoc_files)\nadd_library(libprotoc ${libprotoc_files})\n')
            adapt_host_protobuf(proto)
            self.assertIn('f2) const {', java.read_text())
            text = cmake.read_text()
            self.assertIn('${CMAKE_CURRENT_LIST_DIR}/../src/google/protobuf/compiler/javamicro/*.cc', text)
            self.assertEqual(text.count('aide_javamicro_sources'), 2)
            adapt_host_protobuf(proto)
            self.assertEqual(cmake.read_text().count('aide_javamicro_sources'), 2)

    def test_aapt2_sources_follow_selected_aosp_android_bp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / 'src'
            aapt2 = src / 'base/tools/aapt2'
            aapt2.mkdir(parents=True)
            (aapt2 / 'Android.bp').write_text('cc_library_host_static {\n'
                '    name: "libaapt2",\n    srcs: [\n'
                '        "StringPool.cpp",\n        "util/BigBuffer.cpp",\n'
                '    ],\n}\n')
            (aapt2 / 'StringPool.cpp').touch()
            (aapt2 / 'util').mkdir()
            (aapt2 / 'util/BigBuffer.cpp').touch()
            cmake = root / 'aapt2.cmake'
            cmake.write_text('add_library(libaapt2 STATIC\n ${AAPT2_PROTO_SRC} ${AAPT2_PROTO_HDRS}\n)\n')
            self.assertEqual(adapt_aapt2_sources(src, cmake), ['StringPool.cpp', 'util/BigBuffer.cpp'])
            self.assertTrue(adapt_aapt2_sources(src, cmake) == [])
            self.assertIn('${SRC}/base/tools/aapt2/StringPool.cpp', cmake.read_text())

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

    def test_official_build_tools_inventory_tracks_legacy_capabilities(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / 'official.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('android/source.properties', 'Pkg.Revision=21.0.0\n')
                for name in ('aapt', 'aidl', 'dexdump', 'zipalign'):
                    info = zipfile.ZipInfo('android/' + name)
                    info.external_attr = 0o100755 << 16
                    z.writestr(info, b'ELF')
                info = zipfile.ZipInfo('android/bcc_compat')
                info.external_attr = 0o100755 << 16
                z.writestr(info, b'ELF')
            tools, excluded = _audit_official_native_inventory(archive, '21.0.0')
            self.assertEqual(tools, ['aapt', 'aidl', 'dexdump', 'zipalign'])
            self.assertEqual(excluded, ['bcc_compat'])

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
        data = json.loads(Path('index.json').read_text(encoding='utf-8'))
        self.assertTrue(validate_index(data))
        bt = next(i for i, p in enumerate(data['packages']) if p['kind'] == 'build-tools')
        for field, bad in dict(kind='cmake', version='1.2', id='build-tools-x', label='', source=' ',
                               directoryName='', nestedZip=False, repairTextLinks=False, ollvm={}, size=True,
                               expandedSize=2**34+1, minApi=25, url='x', sha256='A'*64, archiveRoot='x',
                               build={}, upstream={'url': 'http://x'}, prerelease=1, companions=['platform-tools-0.0.0']).items():
            invalid = deepcopy(data)
            invalid['packages'][bt][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_index(invalid)
        data['packages'].append(data['packages'][0])
        with self.assertRaises(ValueError):
            validate_index(data)

    def test_index_explains_latest_stable_companion_fallback(self):
        def release(kind, version):
            tag = kind + '-' + version
            return {'tagName': tag, 'isDraft': False, 'isPrerelease': False,
                    'assets': [{'name': tag + '-aarch64-linux-android.tar.xz',
                                'digest': 'sha256:' + 'a' * 64, 'size': 1}],
                    'body': '<!-- aide-plus-sdk: ' + json.dumps({
                        'package': {'kind': kind, 'version': version,
                                    'source': ('AOSP；没有同大版本已发布 platform-tools，配套使用已发布的最新稳定版 platform-tools-37.0.3'
                                               if kind == 'build-tools' else 'AOSP'),
                                    'expandedSize': 1, 'upstream': {'url': 'https://example.com'}},
                        'build': {'packager': 'fixture', 'date': '2026-12-15'}}) + ' -->'}
        data = build_index([release('build-tools', '33.0.3'), release('platform-tools', '33.0.3')])
        bt = next(p for p in data['packages'] if p['kind'] == 'build-tools')
        self.assertEqual(bt['companions'], ['platform-tools-33.0.3'])
        self.assertNotIn('没有同大版本已发布 platform-tools', bt['source'])
        self.assertTrue(validate_index(data))
        data = build_index([release('build-tools', '21.0.0'), release('platform-tools', '37.0.3')])
        bt = next(p for p in data['packages'] if p['kind'] == 'build-tools')
        self.assertEqual(bt['companions'], ['platform-tools-37.0.3'])
        self.assertEqual(bt['source'].count('没有同大版本已发布 platform-tools'), 1)
        self.assertTrue(validate_index(data))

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
