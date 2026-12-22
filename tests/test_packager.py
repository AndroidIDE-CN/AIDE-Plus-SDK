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
from packager.legacy_port import (adapt_c_package_list_parser, adapt_pre30_build_tools,
                                  adapt_protobuf_target_names)
from packager.native import (adapt_aapt2_flag_remover, adapt_aapt2_sources, adapt_android_log_api,
                             adapt_build_number,
                             adapt_cgroup_api, adapt_legacy_jsoncpp, adapt_legacy_ziparchive,
                             adapt_aidl_generated_headers, adapt_aidl_flex_types,
                             adapt_aidl_sources,
                             adapt_expat_static_link,
                             adapt_dex_file_stream_patch, needs_dex_file_stream_patch,
                             adapt_legacy_android_mk_projects, adapt_dependency_layout,
                             adapt_cmsg_page_size, adapt_legacy_adb, adapt_legacy_boringssl,
                             adapt_fastboot_fd_compat,
                             adapt_adb_usb_dispatch,
                             adapt_bundled_liblog_api,
                             adapt_libbase_log_symbols,
                             adapt_libusb_poll_posix,
                             adapt_libutils_static_init,
                             adapt_log_read_unused,
                             adapt_host_protobuf, link_protobuf_abseil, omit_cmake_target,
                             omit_optional_project,
                             optional_project_reason,
                             patch_abseil_for_googletest,
                             patch_legacy_gmock_warnings,
                             prune_build_tools_optional_libraries, prune_missing_port_sources,
                             replace_port_rule, selected_source_projects)
from packager.upstream import get_official_package


class PackagerTest(unittest.TestCase):
    def test_avb_source_is_selected_only_for_platform_tools(self):
        records = [{'path': 'src/avb', 'url': 'https://android.googlesource.com/platform/external/avb'},
                   {'path': 'src/core', 'url': 'https://android.googlesource.com/platform/system/core'}]
        self.assertEqual([record['path'] for record in selected_source_projects(records, 'platform-tools')],
                         ['src/avb', 'src/core'])
        self.assertEqual([record['path'] for record in selected_source_projects(records, 'build-tools')],
                         ['src/core'])

    def test_port_rule_replacement_accepts_already_adapted_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'CMakeLists.txt'
            path.write_text('add_subdirectory(src/protobuf/cmake EXCLUDE)\n')
            replace_port_rule(directory, 'CMakeLists.txt',
                              'src/protobuf EXCLUDE', 'src/protobuf/cmake EXCLUDE')
            self.assertEqual(path.read_text(),
                             'add_subdirectory(src/protobuf/cmake EXCLUDE)\n')
            with self.assertRaisesRegex(ValueError, 'missing port rule'):
                replace_port_rule(directory, 'CMakeLists.txt', 'old rule', 'missing target')

    def test_legacy_android_mk_projects_get_cmake_entry_points(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for project, sources in (('expat', ('lib/xmlparse.c', 'lib/xmlrole.c', 'lib/xmltok.c')),
                                     ('tinyxml2', ('tinyxml2.cpp',))):
                path = root / project
                path.mkdir()
                for source in sources:
                    file = path / source
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.touch()
                (path / 'Android.bp').write_text(
                    'cc_library {\n    srcs: [\n' +
                    ''.join(f'        "{source}",\n' for source in sources) +
                    '    ],\n}\n')
            adapt_legacy_android_mk_projects(root)
            expat = (root / 'expat/CMakeLists.txt').read_text()
            tinyxml2 = (root / 'tinyxml2/CMakeLists.txt').read_text()
            self.assertIn('add_library(expat STATIC', expat)
            self.assertIn('HAVE_EXPAT_CONFIG_H', expat)
            self.assertIn('$' + '{CMAKE_CURRENT_SOURCE_DIR}/lib/xmltok.c', expat)
            self.assertIn('add_library(tinyxml2 STATIC', tinyxml2)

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
        self.assertEqual(nearest_project_tag('platform-tools-32.0.0',
                                             ['android-12.0.0_r1'],
                                             {(12, 0): 31, (12, 1): 32}),
                         'android-12.0.0_r1')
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

    def test_dependency_layout_skips_missing_zstd_cmake_entry_point(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            pcre_cmake = port / 'src/pcre/dist2/CMakeLists.txt'
            pcre_cmake.parent.mkdir(parents=True)
            pcre_cmake.touch()
            zopfli = port / 'src/zopfli/src/zopfli'
            zopfli.mkdir(parents=True)
            (zopfli / 'zopfli_lib.c').touch()
            root = port / 'CMakeLists.txt'
            root.write_text('add_subdirectory(src/zstd/build/cmake EXCLUDE_FROM_ALL)\n')
            adapt_dependency_layout(port, include_compression=False)
            self.assertNotIn('src/zstd/build/cmake', root.read_text())

            zstd_cmake = port / 'src/zstd/build/cmake/CMakeLists.txt'
            zstd_cmake.parent.mkdir(parents=True)
            zstd_cmake.touch()
            root.write_text('add_subdirectory(src/zstd/build/cmake EXCLUDE_FROM_ALL)\n')
            adapt_dependency_layout(port, include_compression=False)
            self.assertIn('add_subdirectory(src/zstd/build/cmake EXCLUDE_FROM_ALL)', root.read_text())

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
        self.assertEqual(optional_project_reason('src/avb', 'platform-tools', 25, 0),
                         'fastboot predates Android Verified Boot headers at API 25')
        self.assertIsNone(optional_project_reason('src/avb', 'platform-tools', 29, 0))
        self.assertIsNotNone(optional_project_reason('src/openscreen', 'platform-tools', 30, 0))
        self.assertIsNone(optional_project_reason('src/openscreen', 'platform-tools', 31, 0))
        self.assertIsNotNone(optional_project_reason('src/abseil-cpp', 'build-tools', 35, 35))
        self.assertIsNone(optional_project_reason('src/abseil-cpp', 'build-tools', 36, 36))
        self.assertIsNone(optional_project_reason('src/abseil-cpp', 'build-tools', 37, 37))
        self.assertIsNotNone(optional_project_reason('src/fmtlib', 'platform-tools', 30, 0))
        self.assertIsNotNone(optional_project_reason('src/zstd', 'platform-tools', 29, 0))
        self.assertIsNone(optional_project_reason('src/zstd', 'platform-tools', 30, 0))
        self.assertIsNotNone(optional_project_reason('src/brotli', 'platform-tools', 25, 0))
        self.assertIsNotNone(optional_project_reason('src/incremental_delivery', 'platform-tools', 29, 0))
        self.assertIsNone(optional_project_reason('src/incremental_delivery', 'platform-tools', 30, 0))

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

    def test_unneeded_legacy_incfs_is_removed_from_cmake(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            (port / 'lib').mkdir()
            (port / 'platform-tools').mkdir()
            (port / 'CMakeLists.txt').write_text(
                'add_subdirectory(src/incremental_delivery EXCLUDE_FROM_ALL)\n')
            (port / 'lib/CMakeLists.txt').write_text('include(libincfs.cmake)\n')
            (port / 'lib/libandroidfw.cmake').write_text(
                'target_include_directories(libandroidfw PRIVATE\n'
                '    ${SRC}/incremental_delivery/incfs/util/include\n)\n'
                'target_link_libraries(libandroidfw PUBLIC libincfs)\n')
            (port / 'platform-tools/adb.cmake').write_text(
                'target_link_libraries(adb\n    libincfs\n    libbase\n)\n')
            omit_optional_project(port, 'incremental_delivery')
            self.assertNotIn('incremental_delivery', (port / 'CMakeLists.txt').read_text())
            self.assertNotIn('libincfs.cmake', (port / 'lib/CMakeLists.txt').read_text())
            self.assertNotIn('libincfs', (port / 'lib/libandroidfw.cmake').read_text())
            self.assertNotIn('libincfs', (port / 'platform-tools/adb.cmake').read_text())

    def test_missing_optional_libraries_drop_inline_and_abseil_links(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            (port / 'lib').mkdir()
            (port / 'CMakeLists.txt').write_text('')
            (port / 'lib/CMakeLists.txt').write_text('')
            cmake = port / 'lib/libandroidfw.cmake'
            cmake.write_text('target_link_libraries(libandroidfw PUBLIC fmt::fmt)\n'
                             'target_link_libraries(adb\n    absl::base\n'
                             '    absl::strings\n    libbase\n)\n')
            omit_optional_project(port, 'fmtlib')
            omit_optional_project(port, 'abseil-cpp')
            self.assertNotIn('fmt::fmt', cmake.read_text())
            self.assertNotIn('absl::', cmake.read_text())
            self.assertIn('    libbase\n', cmake.read_text())

    def test_obsolete_platform_tools_targets_are_removed_from_cmake(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            cmake = port / 'platform-tools/adb.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('add_library(libadb_pairing_connection STATIC\n'
                             '    ${SRC}/adb/pairing_connection/pairing_connection.cpp\n'
                             '    )\n'
                             'target_include_directories(libadb_pairing_connection PRIVATE\n'
                             '    ${SRC}/adb\n'
                             '    )\n'
                             'target_link_libraries(adb\n'
                             '    libadb_pairing_connection\n'
                             '    libadb\n'
                             ')\n')
            omit_cmake_target(port, 'libadb_pairing_connection')
            text = cmake.read_text()
            self.assertNotIn('add_library(libadb_pairing_connection', text)
            self.assertNotIn('target_include_directories(libadb_pairing_connection', text)
            self.assertNotIn('    libadb_pairing_connection\n', text)
            self.assertIn('    libadb\n', text)

    def test_legacy_adb_uses_android_10_crypto_utils_and_drops_new_libraries(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            cmake = port / 'platform-tools/adb.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('add_library(libadb_pairing_connection STATIC\n'
                             '    ${SRC}/adb/pairing_connection/pairing_connection.cpp\n'
                             '    )\n'
                             'target_link_libraries(adb\n'
                             '    libadb_pairing_connection\n'
                             '    libcrypto\n'
                             ')\n'
                             'add_library(libcrypto STATIC\n'
                             '    ${SRC}/core/libcrypto_utils/android_pubkey.cpp\n'
                             ')\n')
            fastboot = port / 'platform-tools/fastboot.cmake'
            fastboot.write_text('target_compile_definitions(fastboot PRIVATE\n'
                                '    -DANDROID_BASE_UNIQUE_FD_DISABLE_IMPLICIT_CONVERSION\n'
                                '    -D_GNU_SOURCE\n)\n')
            (port / 'src/adb/client').mkdir(parents=True)
            (port / 'src/adb/transport_local.cpp').write_text('// selected AOSP source\n')
            (port / 'src/adb/transport_usb.cpp').write_text('// selected AOSP source\n')
            (port / 'src/adb/client/usb_dispatch.cpp').write_text('// selected AOSP source\n')
            adapt_legacy_adb(port)
            text = cmake.read_text()
            self.assertNotIn('libadb_pairing_connection', text)
            self.assertIn('${SRC}/core/libcrypto_utils/android_pubkey.c', text)
            self.assertNotIn('android_pubkey.cpp', text)
            self.assertIn('libcrypto', text)
            self.assertNotIn('ANDROID_BASE_UNIQUE_FD_DISABLE_IMPLICIT_CONVERSION', fastboot.read_text())
            self.assertIn('-D_GNU_SOURCE', fastboot.read_text())
            for target in ('libadb', 'libfastdeploy', 'adb'):
                self.assertIn(f'target_include_directories({target} PRIVATE ${{SRC}}/core/libutils/include)',
                              cmake.read_text())
            for relative in ('transport_local.cpp', 'transport_usb.cpp', 'client/usb_dispatch.cpp'):
                self.assertIn(f'target_sources(libadb PRIVATE ${{SRC}}/adb/{relative})', cmake.read_text())
            self.assertIn('target_compile_definitions(libfastdeploy PRIVATE ADB_HOST=1)', cmake.read_text())

    def test_legacy_fastboot_keeps_unique_fd_conversions(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            fastboot = port / 'platform-tools/fastboot.cmake'
            fastboot.parent.mkdir(parents=True)
            fastboot.write_text('target_compile_definitions(fastboot PRIVATE\n'
                                '    -DANDROID_BASE_UNIQUE_FD_DISABLE_IMPLICIT_CONVERSION\n'
                                '    -D_GNU_SOURCE\n)\n')
            adapt_fastboot_fd_compat(port)
            text = fastboot.read_text()
            self.assertNotIn('ANDROID_BASE_UNIQUE_FD_DISABLE_IMPLICIT_CONVERSION', text)
            self.assertIn('-D_GNU_SOURCE', text)

    def test_adb_usb_lifecycle_dispatch_is_added_once_when_source_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            cmake = port / 'platform-tools/adb.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('add_executable(adb main.cpp)\n')
            source = port / 'src/adb/client/usb_dispatch.cpp'
            source.parent.mkdir(parents=True)
            source.write_text('// AOSP dispatcher implementation\n')
            self.assertTrue(adapt_adb_usb_dispatch(port))
            self.assertFalse(adapt_adb_usb_dispatch(port))
            self.assertEqual(cmake.read_text().count('${SRC}/adb/client/usb_dispatch.cpp'), 1)

    def test_libbase_build_includes_selected_log_adapter(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            source = port / 'src/libbase/liblog_symbols.cpp'
            source.parent.mkdir(parents=True)
            source.write_text('// selected AOSP implementation\n')
            cmake = port / 'lib/libbase.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('    ${SRC}/libbase/logging.cpp\n')
            adapt_libbase_log_symbols(port)
            self.assertEqual(cmake.read_text(),
                             '    ${SRC}/libbase/logging.cpp\n'
                             '    ${SRC}/libbase/liblog_symbols.cpp\n')

    def test_libusb_build_includes_posix_pipe_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            source = port / 'src/libusb/libusb/os/poll_posix.c'
            source.parent.mkdir(parents=True)
            source.write_text('int usbi_pipe(int pipefd[2]);\n')
            cmake = port / 'lib/libusb.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('    ${SRC}/libusb/libusb/os/linux_usbfs.c\n')
            adapt_libusb_poll_posix(port)
            self.assertEqual(cmake.read_text(),
                             '    ${SRC}/libusb/libusb/os/linux_usbfs.c\n'
                             '    ${SRC}/libusb/libusb/os/poll_posix.c\n')

    def test_android_9_uses_the_dalvik_dexdump_and_a_usable_tinyxml2_export(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            files = {
                'CMakeLists.txt': 'add_subdirectory(src/protobuf/cmake EXCLUDE_FROM_ALL)\n',
                'lib/libpackagelistparser.cmake': 'add_library(libpackagelistparser STATIC)\n',
                'build-tools/dexdump.cmake': 'add_library(libdexfile STATIC dex_file.cc)\n',
                'src/art/libdexfile/Android.bp': '',
                'src/dalvik/dexdump/DexDump.cpp': '',
                'src/dalvik/libdex/SysUtil.cpp': '#include <nativehelper/JNIHelp.h>\n',
                'src/tinyxml2/CMakeLists.txt': 'option(BUILD_STATIC_LIBS "build as static library" OFF)\n',
            }
            for name, text in files.items():
                path = port / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            adapt_pre30_build_tools(port, omit_cmake_target)
            dexdump = (port / 'build-tools/dexdump.cmake').read_text()
            self.assertIn('${SRC}/dalvik/dexdump/DexDump.cpp', dexdump)
            self.assertNotIn('libdexfile', dexdump)
            self.assertEqual((port / 'src/dalvik/libdex/SysUtil.cpp').read_text(), '#include <unistd.h>\n')
            self.assertIn('library" ON)', (port / 'src/tinyxml2/CMakeLists.txt').read_text())

    def test_liblog_units_follow_android_bp_across_the_c_to_cpp_rename(self):
        for unit, added in (('logger_write.c', 1), ('logger_write.cpp', 0)):
            with tempfile.TemporaryDirectory() as directory:
                port = Path(directory)
                for name, text in {
                        'CMakeLists.txt': '',
                        'lib/liblog.cmake': 'add_library(liblog STATIC\n    ${SRC}/logging/liblog/logger_write.cpp\n)\n',
                        'src/core/liblog/Android.bp': f'liblog_sources = [\n    "{unit}",\n]\n'}.items():
                    path = port / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text)
                adapt_pre30_build_tools(port, omit_cmake_target)
                lines = (port / 'lib/liblog.cmake').read_text().splitlines()
                self.assertEqual(lines.count('    ${SRC}/core/liblog/' + unit), added)

    def test_android_10_and_older_support_library_names(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            root = port / 'CMakeLists.txt'
            root.write_text('add_subdirectory(src/protobuf/cmake EXCLUDE_FROM_ALL)\n')
            adapt_protobuf_target_names(port)
            adapt_protobuf_target_names(port)
            self.assertEqual(root.read_text().count('add_library(protobuf::libprotoc ALIAS libprotoc)'), 1)
            parser = port / 'lib/libpackagelistparser.cmake'
            parser.parent.mkdir()
            parser.write_text('packagelistparser.cpp\n')
            adapt_c_package_list_parser(port)
            self.assertEqual(parser.read_text(), 'packagelistparser.cpp\n')
            source = port / 'src/core/libpackagelistparser/packagelistparser.c'
            source.parent.mkdir(parents=True)
            source.touch()
            adapt_c_package_list_parser(port)
            self.assertEqual(parser.read_text(), 'packagelistparser.c\n')

    def test_build_number_replaces_literal_and_macro_placeholders(self):
        macro = '#define PLACEHOLDER "SOONG BUILD NUMBER PLACEHOLDER"\n'
        for prefix, value in (('', '"SOONG BUILD NUMBER PLACEHOLDER"'), (macro, 'PLACEHOLDER')):
            with tempfile.TemporaryDirectory() as directory:
                port = Path(directory)
                adapt_build_number(port, '28.0.3')
                source = port / 'src/soong/cc/libbuildversion/libbuildversion.cpp'
                source.parent.mkdir(parents=True)
                source.write_text(f'{prefix}char soong_build_number[128] = {value};\n')
                adapt_build_number(port, '28.0.3')
                adapt_build_number(port, '28.0.3')
                self.assertEqual(source.read_text(), f'{prefix}char soong_build_number[128] = "28.0.3";\n')

    def test_libutils_static_init_is_built_only_when_the_tree_has_it(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            cmake = port / 'lib/libutils.cmake'
            cmake.parent.mkdir()
            cmake.write_text('add_library(libutils STATIC ${SRC}/core/libutils/String8.cpp)\n')
            self.assertFalse(adapt_libutils_static_init(port))
            self.assertNotIn('Static.cpp', cmake.read_text())
            source = port / 'src/core/libutils/Static.cpp'
            source.parent.mkdir(parents=True)
            source.touch()
            self.assertTrue(adapt_libutils_static_init(port))
            self.assertFalse(adapt_libutils_static_init(port))
            self.assertEqual(cmake.read_text().count(
                'target_sources(libutils PRIVATE ${SRC}/core/libutils/Static.cpp)'), 1)

    def test_legacy_boringssl_warning_rules_include_fipsmodule(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            src = port / 'src'
            (src / 'boringssl/src').mkdir(parents=True)
            (src / 'boringssl/src/CMakeLists.txt').write_text(
                'set(C_CXX_FLAGS "-Werror -Wformat=2")\nadd_subdirectory(crypto)\n')
            header = src / 'boringssl/src/crypto/fipsmodule/bn/internal.h'
            header.parent.mkdir(parents=True)
            header.write_text('void bn_sqr_comba8(BN_ULONG r[16], const BN_ULONG a[4]);\n')
            (header.parent / 'generic.c').write_text(
                'void bn_sqr_comba8(BN_ULONG r[16], const BN_ULONG a[8]) {}\n')
            (port / 'CMakeLists.txt').write_text('add_subdirectory(src/boringssl/src EXCLUDE_FROM_ALL)\n')
            adapt_legacy_boringssl(port, src)
            self.assertIn('const BN_ULONG a[8]', header.read_text())
            self.assertIn('set(C_CXX_FLAGS "-Wformat=2")', (src / 'boringssl/src/CMakeLists.txt').read_text())
            for path in (src / 'boringssl/src/CMakeLists.txt', port / 'CMakeLists.txt'):
                text = path.read_text()
                self.assertIn('foreach(t crypto ssl x509 fipsmodule)', text)
                self.assertIn('-Wno-error=array-parameter', text)

    def test_cmsg_uses_runtime_page_size_for_old_bionic(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)
            path = src / 'libbase/cmsg.cpp'
            path.parent.mkdir(parents=True)
            path.write_text('#include <sys/user.h>\nif (size >= PAGE_SIZE) {}\n')
            path.write_text(path.read_text() + 'auto page = sysconf(_SC_getpagesize());\n')
            properties = src / 'logging/liblog/properties.cpp'
            properties.parent.mkdir(parents=True)
            properties.write_text('#include <sys/user.h>\nif (size >= PAGE_SIZE) {}\n')
            adapt_cmsg_page_size(src)
            text = path.read_text()
            self.assertIn('#include <unistd.h>', text)
            self.assertIn('size >= getpagesize()', text)
            self.assertNotIn('PAGE_SIZE', text)
            self.assertIn('auto page = getpagesize();', text)
            self.assertNotIn('_SC_getpagesize', text)
            self.assertIn('size >= getpagesize()', properties.read_text())

    def test_bundled_liblog_api_is_visible_at_android_28_minimum(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)
            header = src / 'logging/liblog/include/android/log.h'
            header.parent.mkdir(parents=True)
            header.write_text('#if !defined(__ANDROID__) || __ANDROID_API__ >= 30\n'
                              'void __android_log_set_logger(void);\n'
                              'void __android_log_set_default_tag(const char* tag) ;\n#endif\n\n'
                              '#ifdef __cplusplus\n')
            self.assertTrue(adapt_bundled_liblog_api(src))
            text = header.read_text()
            self.assertNotIn('__ANDROID_API__ >= 30', text)
            self.assertIn('void __android_log_set_logger(void);', text)
            self.assertIn('#ifdef __cplusplus', text)

    def test_log_read_keeps_unused_attribute_visible_to_bionic_fortify(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)
            path = src / 'core/include/log/log_read.h'
            path.parent.mkdir(parents=True)
            path.write_text('#include <sys/types.h>\n#ifdef __unused\n'
                            '#define __unused_defined __unused\n#undef __unused\n#endif\n'
                            '#include <fcntl.h>\n#ifdef __unused_defined\n'
                            '#define __unused __attribute__((__unused__))\n#endif\n')
            adapt_log_read_unused(src)
            text = path.read_text()
            self.assertNotIn('#undef __unused', text)
            self.assertIn('#include <fcntl.h>', text)

    def test_protobuf_does_not_link_a_missing_abseil_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)
            (src / 'protobuf/third_party/utf8_range').mkdir(parents=True)
            self.assertFalse(link_protobuf_abseil(src))
            self.assertFalse((src / 'protobuf/third_party/abseil-cpp').exists())
            abseil = src / 'abseil-cpp'
            (abseil / 'absl').mkdir(parents=True)
            self.assertFalse(link_protobuf_abseil(src))
            self.assertFalse((src / 'protobuf/third_party/abseil-cpp').exists())
            (abseil / 'CMakeLists.txt').write_text('project(abseil)\n')
            self.assertTrue(link_protobuf_abseil(src))
            self.assertTrue((src / 'protobuf/third_party/abseil-cpp').is_symlink())

    def test_missing_abseil_config_is_not_patched_as_a_required_source(self):
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory)
            self.assertFalse(patch_abseil_for_googletest(src))
            config = src / 'abseil-cpp/CMakeLists.txt'
            config.parent.mkdir(parents=True)
            config.write_text('set(GTEST_ROOT /usr/src/googletest)\n')
            self.assertTrue(patch_abseil_for_googletest(src))
            self.assertIn('${CMAKE_SOURCE_DIR}/src/googletest', config.read_text())

    def test_legacy_gmock_warning_compatibility_is_scoped_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            cmake = Path(directory) / 'CMakeLists.txt'
            cmake.write_text('add_subdirectory(src/googletest EXCLUDE_FROM_ALL)\n')
            self.assertTrue(patch_legacy_gmock_warnings(cmake, 30))
            self.assertFalse(patch_legacy_gmock_warnings(cmake, 30))
            text = cmake.read_text()
            self.assertIn('if(TARGET gmock)', text)
            self.assertIn('-Wno-error=deprecated-copy', text)
            self.assertNotIn('target_compile_options(gtest', text)
            self.assertFalse(patch_legacy_gmock_warnings(cmake, 33))

    def test_android_11_log_api_declarations_follow_local_api_floor(self):
        with tempfile.TemporaryDirectory() as directory:
            header = Path(directory) / 'logging/liblog/include/android/log.h'
            header.parent.mkdir(parents=True)
            header.write_text('#if !defined(__ANDROID__) || __ANDROID_API__ >= 30\n'
                              'int foo(void) __INTRODUCED_IN(30);\n#endif\n')
            self.assertTrue(adapt_android_log_api(directory))
            text = header.read_text()
            self.assertIn('__ANDROID_API__ >= 28', text)
            self.assertNotIn('__INTRODUCED_IN(30)', text)

    def test_android_11_cgroup_declarations_follow_local_api_floor(self):
        with tempfile.TemporaryDirectory() as directory:
            header = Path(directory) / 'core/libprocessgroup/cgrouprc/include/android/cgrouprc.h'
            header.parent.mkdir(parents=True)
            header.write_text('#if __ANDROID_API__ >= __ANDROID_API_Q__\n'
                              '#if __ANDROID_API__ >= __ANDROID_API_R__\n#endif\n#endif\n')
            self.assertTrue(adapt_cgroup_api(directory))
            text = header.read_text()
            self.assertEqual(text.count('__ANDROID_API__ >= 28'), 2)

    def test_old_ziparchive_is_scoped_to_cpp17(self):
        with tempfile.TemporaryDirectory() as directory:
            cmake = Path(directory) / 'lib/libziparchive.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('add_library(libziparchive STATIC zip_archive.cc)\n')
            self.assertTrue(adapt_legacy_ziparchive(directory, 30))
            self.assertFalse(adapt_legacy_ziparchive(directory, 30))
            self.assertIn('CXX_STANDARD 17', cmake.read_text())
            self.assertFalse(adapt_legacy_ziparchive(directory, 33))

    def test_api31_and_32_ziparchive_use_cpp20_for_std_span(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for major in (31, 32):
                port = root / str(major)
                cmake = port / 'lib/libziparchive.cmake'
                cmake.parent.mkdir(parents=True)
                cmake.write_text('add_library(libziparchive STATIC zip_archive.cc)\n')
                self.assertTrue(adapt_legacy_ziparchive(port, major))
                self.assertFalse(adapt_legacy_ziparchive(port, major))
                text = cmake.read_text()
                self.assertIn('CXX_STANDARD 20', text)
                self.assertNotIn('CXX_STANDARD 17', text)

    def test_legacy_jsoncpp_link_name_matches_checked_out_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'CMakeLists.txt'
            root.write_text('add_subdirectory(src/jsoncpp EXCLUDE_FROM_ALL)\n')
            cmake = Path(directory) / 'build-tools/aapt.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('target_link_libraries(aapt jsoncpp_static)\n')
            self.assertTrue(adapt_legacy_jsoncpp(directory, 30))
            self.assertFalse(adapt_legacy_jsoncpp(directory, 30))
            self.assertIn('add_library(jsoncpp_lib ALIAS jsoncpp_static)', root.read_text())
            self.assertIn('jsoncpp_lib', cmake.read_text())
            self.assertFalse(adapt_legacy_jsoncpp(directory, 33))

    def test_legacy_aidl_includes_generated_parser_header_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            cmake = Path(directory) / 'build-tools/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('add_executable(aidl main.cpp)\n')
            self.assertTrue(adapt_aidl_generated_headers(directory, 30))
            self.assertFalse(adapt_aidl_generated_headers(directory, 30))
            self.assertIn('$' + '{SRC}/aidl', cmake.read_text())
            self.assertFalse(adapt_aidl_generated_headers(directory, 33))

    def test_aidl_flex_scanner_uses_bison_cpp_types(self):
        with tempfile.TemporaryDirectory() as directory:
            header = Path(directory) / 'aidl/aidl_language_y-module.h'
            header.parent.mkdir(parents=True)
            header.write_text('#include <aidl_language_y.h>\n')
            self.assertTrue(adapt_aidl_flex_types(directory))
            self.assertFalse(adapt_aidl_flex_types(directory))
            text = header.read_text()
            self.assertIn('#define YYSTYPE yy::parser::semantic_type', text)
            self.assertIn('#define YYLTYPE yy::parser::location_type', text)
        with tempfile.TemporaryDirectory() as directory:
            scanner = Path(directory) / 'aidl/aidl_language_l.ll'
            scanner.parent.mkdir(parents=True)
            scanner.write_text('#include \"aidl_language_y.h\"\n')
            self.assertTrue(adapt_aidl_flex_types(directory))
            self.assertFalse(adapt_aidl_flex_types(directory))
            text = scanner.read_text()
            self.assertIn('#define YYSTYPE yy::parser::semantic_type', text)
            self.assertIn('#define YYLTYPE yy::parser::location_type', text)

    def test_aidl_cmake_sources_follow_aosp_android_bp(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            bp = port / 'src/aidl/Android.bp'
            bp.parent.mkdir(parents=True)
            bp.write_text('cc_defaults {\nname: "aidl_defaults", static_libs: ["libgtest"],\n}\n'
                          'cc_library_static { name: "libaidl-common", srcs: [\n'
                          '"main.cpp", "ast_cpp.cpp", "line_reader.cpp",\n] \n}\n')
            (bp.parent / 'ast_cpp.cpp').touch()
            (bp.parent / 'line_reader.cpp').touch()
            cmake = port / 'build-tools/aidl.cmake'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('add_executable(aidl $' + '{SRC}/aidl/main.cpp)\n')
            self.assertEqual(adapt_aidl_sources(port), ['ast_cpp.cpp', 'line_reader.cpp'])
            self.assertEqual(adapt_aidl_sources(port), [])
            result = cmake.read_text()
            self.assertIn('target_link_libraries(aidl gtest)', result)
            self.assertEqual(result.count('target_link_libraries(aidl gtest)'), 1)
            self.assertIn('$' + '{SRC}/aidl/ast_cpp.cpp', result)
            self.assertIn('$' + '{SRC}/aidl/line_reader.cpp', result)

    def test_legacy_expat_is_built_as_static_library(self):
        with tempfile.TemporaryDirectory() as directory:
            cmake = Path(directory) / 'expat/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('option(EXPAT_SHARED_LIBS "build a shared expat library" ON)\n')
            self.assertTrue(adapt_expat_static_link(directory, 30))
            self.assertIn('EXPAT_SHARED_LIBS "build a shared expat library" OFF', cmake.read_text())
            self.assertFalse(adapt_expat_static_link(directory, 30))
            self.assertFalse(adapt_expat_static_link(directory, 35))
            cmake.write_text('option(BUILD_shared "build a shared expat library" ON)\n')
            self.assertTrue(adapt_expat_static_link(directory, 28))
            self.assertIn('BUILD_shared "build a shared expat library" OFF', cmake.read_text())

    def test_art_stream_operator_patch_is_skipped_when_aosp_has_definition(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'art/libdexfile/dex/dex_file.cc'
            source.parent.mkdir(parents=True)
            source.write_text('std::ostream& operator<<(std::ostream& os, '
                              'const EncodedArrayValueIterator::ValueType& rhs) { return os; }\n')
            self.assertFalse(needs_dex_file_stream_patch(directory))
            source.write_text('std::ostream& operator<<(std::ostream& os, '
                              'EncodedArrayValueIterator::ValueType rhs) { return os; }\n')
            self.assertFalse(needs_dex_file_stream_patch(directory))
            source.write_text('// operator implemented in port patch\n')
            self.assertTrue(needs_dex_file_stream_patch(directory))

    def test_art_stream_patch_matches_source_declaration(self):
        with tempfile.TemporaryDirectory() as directory:
            header = Path(directory) / 'art/libdexfile/dex/dex_file.h'
            header.parent.mkdir(parents=True)
            patch = Path(directory) / 'dex_file.cc.patch'
            patch.write_text('+' + 'std::ostream& operator<<(std::ostream& os, '
                             'EncodedArrayValueIterator::ValueType rhs) {\n')
            header.write_text('std::ostream& operator<<(std::ostream& os, '
                              'const EncodedArrayValueIterator::ValueType& code);\n')
            self.assertTrue(adapt_dex_file_stream_patch(patch, directory))
            self.assertIn('const EncodedArrayValueIterator::ValueType& rhs', patch.read_text())
            self.assertFalse(adapt_dex_file_stream_patch(patch, directory))

            header.write_text('std::ostream& operator<<(std::ostream& os, '
                              'EncodedArrayValueIterator::ValueType code);\n')
            patch.write_text('+' + 'std::ostream& operator<<(std::ostream& os, '
                             'EncodedArrayValueIterator::ValueType rhs) {\n')
            self.assertFalse(adapt_dex_file_stream_patch(patch, directory))
            self.assertIn('ValueType rhs)', patch.read_text())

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
