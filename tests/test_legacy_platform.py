import tempfile
import unittest
from pathlib import Path

from packager.legacy_platform import (adapt_android7_core, adapt_android7_e2fsprogs,
                                      adapt_android7_log_device,
                                      adapt_fastboot_filesystems, adapt_fastboot_tmpfile,
                                      adapt_pcre1, blueprint_sources, make_modules,
                                      replace_sources)


class LegacyPlatformTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.port = Path(directory.name)

    def write(self, name, text):
        path = self.port / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_android_mk_host_modules_keep_only_linux_sources(self):
        path = self.write('Android.mk', '''LOCAL_PATH := $(call my-dir)
COMMON := \\
    adb.cpp \\
    sockets.cpp \\

include $(CLEAR_VARS)
LOCAL_MODULE := libadb
LOCAL_SRC_FILES := $(COMMON) usb_device.cpp
include $(BUILD_STATIC_LIBRARY)

include $(CLEAR_VARS)
LOCAL_MODULE := libadb
LOCAL_SRC_FILES := $(COMMON) client.cpp
LOCAL_SRC_FILES += transport.cpp # comment
LOCAL_SRC_FILES_linux := usb_linux.cpp
LOCAL_SRC_FILES_windows := usb_windows.cpp
include $(BUILD_HOST_STATIC_LIBRARY)
''')
        self.assertEqual(make_modules(path), {
            'libadb': ['adb.cpp', 'sockets.cpp', 'client.cpp', 'transport.cpp', 'usb_linux.cpp']})

    def test_replace_sources_touches_one_target(self):
        cmake = self.write('adb.cmake', 'add_library(libadb STATIC\n    ${SRC}/adb/new.cpp\n    )\n'
                                        'add_executable(adb\n    ${SRC}/adb/main.cpp\n)\n')
        replace_sources(cmake, 'libadb', ['core/adb/adb.cpp'])
        self.assertEqual(cmake.read_text(),
                         'add_library(libadb STATIC\n    ${SRC}/core/adb/adb.cpp\n)\n'
                         'add_executable(adb\n    ${SRC}/adb/main.cpp\n)\n')
        with self.assertRaises(ValueError):
            replace_sources(cmake, 'fastboot', ['core/fastboot/fs.cpp'])

    def test_blueprint_sources_reads_common_list_only(self):
        path = self.write('Android.bp', '''cc_library {
    name: "libext4_utils",
    host_supported: true,
    srcs: [
        "make_ext4fs.c",
        "wipe.c",
    ],
    target: { android: { srcs: ["key_control.cpp"] } },
}
''')
        self.assertEqual(blueprint_sources(path, 'libext4_utils'), ['make_ext4fs.c', 'wipe.c'])
        self.assertEqual(blueprint_sources(self.port / 'absent.bp', 'libext4_utils'), [])

    def test_fastboot_links_the_image_generators_it_calls(self):
        generators = self.write('src/core/fastboot/fs.cpp', 'make_f2fs_sparse_fd(fd); make_ext4fs_sparse_fd(fd);')
        self.write('src/f2fs-tools/Android.mk', 'include $(CLEAR_VARS)\nLOCAL_MODULE := libf2fs_fmt_host\n'
                   'LOCAL_SRC_FILES := lib/libf2fs.c mkfs/f2fs_format_utils.c\ninclude $(BUILD_HOST_STATIC_LIBRARY)\n')
        self.write('src/extras/f2fs_utils/f2fs_utils.c', 'c.start_sector = 0;')
        writer = self.write('src/extras/f2fs_utils/f2fs_ioutils.c',
                            'int dev_write_block(void *buf, __u64 blk_addr)\n{\n'
                            '\tassert(false); // Must not be invoked.\n\treturn 0;\n}\n')
        self.write('src/extras/ext4_utils/Android.bp',
                   'cc_library {\n    name: "libext4_utils",\n    srcs: ["wipe.c"],\n}\n')
        formats = self.write('platform-tools/f2fs-tools.cmake', '')
        fastboot = self.write('platform-tools/fastboot.cmake', '')
        adapt_fastboot_filesystems(self.port)
        self.assertIn('${SRC}/f2fs-tools/lib/libf2fs.c', formats.read_text())
        self.assertNotIn('f2fs_format_utils.c', formats.read_text())
        self.assertIn('${SRC}/extras/ext4_utils/wipe.c', formats.read_text())
        self.assertIn('target_link_libraries(fastboot libfastboot_f2fs libfastboot_ext4)', fastboot.read_text())

        self.assertIn('c.devices[0].total_sectors = c.total_sectors;',
                      (self.port / 'src/extras/f2fs_utils/f2fs_utils.c').read_text())
        self.assertIn('return dev_write(buf, blk_addr << F2FS_BLKSIZE_BITS, F2FS_BLKSIZE);', writer.read_text())

        # Android 9 runs mke2fs and make_f2fs instead.
        generators.write_text('exec_cmd(path, argv);')
        formats.write_text('')
        fastboot.write_text('')
        adapt_fastboot_filesystems(self.port)
        self.assertEqual(formats.read_text() + fastboot.read_text(), '')

    def test_fastboot_temporary_files_follow_tmpdir(self):
        source = self.write('fastboot.cpp', '#ifdef _WIN32\n#else\n\nstatic std::string make_temporary_directory() {\n'
                            '    const char *tmpdir;\n}\n#endif\nfd = fileno(tmpfile());\n')
        adapt_fastboot_tmpfile(source)
        text = source.read_text()
        self.assertLess(text.index('#define tmpfile tmpdir_tmpfile'), text.index('make_temporary_directory'))
        windows = 'fd = tmpfile();\n#else\nfd = mkstemp(path);\n'
        source.write_text(windows)
        adapt_fastboot_tmpfile(source)
        self.assertEqual(source.read_text(), windows)

    def test_pcre1_replaces_pcre2_only_when_the_tree_has_it(self):
        selinux = self.write('lib/libselinux.cmake', '    -DUSE_PCRE2\n    ${SRC}/pcre/include\n')
        adb = self.write('platform-tools/adb.cmake', '    pcre2-8\n')
        adapt_pcre1(self.port)
        self.assertEqual(adb.read_text(), '    pcre2-8\n')
        self.write('src/pcre/pcre.h', '')
        self.write('src/pcre/Android.mk', 'include $(CLEAR_VARS)\nLOCAL_MODULE := libpcre\n'
                   'LOCAL_SRC_FILES := dist/pcre_exec.c\ninclude $(BUILD_HOST_STATIC_LIBRARY)\n')
        adapt_pcre1(self.port)
        self.assertEqual(adb.read_text(), '    pcre\n')
        self.assertEqual(selinux.read_text(), '    ${SRC}/pcre\n')
        self.assertIn('dist/pcre_exec.c', (self.port / 'src/pcre/CMakeLists.txt').read_text())

    def test_android_mk_skips_the_branch_for_other_hosts(self):
        path = self.write('Android.mk', '''include $(CLEAR_VARS)
LOCAL_MODULE := mke2fs_host
LOCAL_SRC_FILES := mke2fs.c.arm
ifeq ($(HOST_OS),linux)
LOCAL_CFLAGS := -DHAVE_ERRNO_H -DHAVE_LSEEK64
else
LOCAL_CFLAGS := -DHAVE_ERRNO_H
endif
include $(BUILD_HOST_EXECUTABLE)
''')
        self.assertEqual(make_modules(path), {'mke2fs_host': ['mke2fs.c']})
        self.assertEqual(make_modules(path, 'LOCAL_CFLAGS'), {'mke2fs_host': ['-DHAVE_ERRNO_H', '-DHAVE_LSEEK64']})

    def test_android7_e2fsprogs_keeps_android_mk_definitions(self):
        for directory, module in (('lib/blkid', 'libext2_blkid-host'), ('lib/et', 'libext2_com_err-host'),
                                  ('lib/e2p', 'libext2_e2p-host'), ('lib/uuid', 'libext2_uuid-host'),
                                  ('lib/ext2fs', 'libext2fs-host'), ('lib/quota', 'libext2_quota-host'),
                                  ('e2fsck', 'libext2_profile-host'), ('misc', 'mke2fs_host')):
            self.write(f'src/e2fsprogs/{directory}/Android.mk',
                       f'include $(CLEAR_VARS)\nLOCAL_MODULE := {module}\nLOCAL_SRC_FILES := unit.c\n'
                       'LOCAL_CFLAGS := -O2 -DHAVE_ERRNO_H\ninclude $(BUILD_HOST_SHARED_LIBRARY)\n')
        cmake = self.write('platform-tools/e2fsprogs.cmake', 'modern')
        adapt_android7_e2fsprogs(self.port)
        text = cmake.read_text()
        self.assertIn('add_library(libext2_profile STATIC\n    ${SRC}/e2fsprogs/e2fsck/unit.c\n)', text)
        self.assertIn('target_compile_definitions(mke2fs PRIVATE HAVE_ERRNO_H)', text)

        self.write('src/e2fsprogs/lib/config.h', '')
        cmake.write_text('modern')
        adapt_android7_e2fsprogs(self.port)
        self.assertEqual(cmake.read_text(), 'modern')

    def test_android7_core_uses_host_units(self):
        self.write('src/core/libcutils/Android.mk', 'include $(CLEAR_VARS)\nLOCAL_MODULE := libcutils\n'
                   'LOCAL_SRC_FILES := fs.c\ninclude $(BUILD_HOST_STATIC_LIBRARY)\n')
        cutils = self.write('lib/libcutils.cmake', 'add_library(libcutils STATIC\n    ${SRC}/core/new.cpp\n)\n')
        utils = self.write('lib/libutils.cmake', '    ${SRC}/core/libutils/SystemClock.cpp\n'
                                                 '    ${SRC}/core/libutils/Timers.cpp\n')
        self.write('src/core/libutils/SystemClock.cpp', '#include <linux/android_alarm.h>\n')
        fs = self.write('src/core/libcutils/fs.c', 'open(path, O_CREAT | O_NOFOLLOW | O_RDONLY)')
        for name in ('adb/sockets.cpp', 'include/cutils/jstring.h', 'include/cutils/properties.h'):
            self.write('src/core/' + name, '')
        adapt_android7_core(self.port)
        self.assertIn('${SRC}/core/libcutils/fs.c', cutils.read_text())
        self.assertNotIn('SystemClock', utils.read_text())
        self.assertIn('Timers', utils.read_text())
        self.assertEqual(fs.read_text(), 'open(path, O_CREAT | O_NOFOLLOW | O_RDONLY, 0600)')

    def test_android7_log_device_yields_to_the_device_level_check(self):
        unit = self.write('src/core/liblog/fake_log_device.c',
                          'static void setRedirects()\n{\n'
                          '    redirectOpen = (int (*)(const char *pathName, int flags))open;\n}\n\n'
                          'LIBLOG_ABI_PUBLIC int __android_log_is_loggable(int prio)\n{\n    return prio;\n}\n')
        adapt_android7_log_device(self.port)
        text = unit.read_text()
        self.assertLess(text.index('static int deviceOpen'), text.index('static void setRedirects'))
        self.assertIn('redirectOpen = deviceOpen;', text)
        self.assertIn('#if !defined(__ANDROID__)\nLIBLOG_ABI_PUBLIC int __android_log_is_loggable', text)


if __name__ == '__main__':
    unittest.main()
