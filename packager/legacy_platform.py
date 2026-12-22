"""Source lists for the Android 7 to 9 adb and fastboot, read from Android.mk."""
import re
from pathlib import Path

from . import require


def make_modules(path, field='LOCAL_SRC_FILES'):
    """Return one Linux host field, normally the sources, of each Android.mk module."""
    variables, modules, local = {}, {}, {}
    linux = other_host = False

    def expand(value):
        while match := re.search(r'\$\((\w+)\)', value):
            value = value.replace(match[0], ' '.join(variables.get(match[1], [])))
        return value.split()

    text = re.sub(r'\\\n', ' ', Path(path).read_text(encoding='utf-8'))
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if line.startswith('if'):
            linux, other_host = line == 'ifeq ($(HOST_OS),linux)', False
        elif line in ('else', 'endif'):
            linux, other_host = False, linux and line == 'else'
        if other_host:
            continue
        if line == 'include $(CLEAR_VARS)':
            local = {}
        elif line.startswith('include $(BUILD_HOST_') and 'LOCAL_MODULE' in local:
            modules[local['LOCAL_MODULE'][0]] = [
                word.removesuffix('.arm')  # an instruction set choice, not part of the name
                for word in local.get(field, []) + local.get(field + '_linux', [])]
        elif match := re.fullmatch(r'(\w+)\s*(:=|\+=)\s*(.*)', line):
            name, operator, value = match.groups()
            scope = local if name.startswith('LOCAL_') else variables
            # Functions such as $(call my-dir) never contribute sources.
            words = [] if re.search(r'\$\(\w+ ', value) else expand(value)
            scope[name] = (scope.get(name, []) if operator == '+=' else []) + words
    return modules


def replace_sources(cmake, target, paths, extra=''):
    """Replace the source list of one add_library or add_executable call."""
    text = cmake.read_text()
    pattern = re.compile(r'(?m)^(add_(?:library|executable)\(' + re.escape(target) + r'(?: STATIC)?)\n[^)]*\)')
    require(len(pattern.findall(text)) == 1, f'{cmake.name}: no single {target} source list')
    lines = ''.join('    ${SRC}/' + path + '\n' for path in paths)
    cmake.write_text(pattern.sub(lambda match: match[1] + '\n' + lines + extra + ')', text))


def adapt_pre29_platform_tools(port, version, omit_target):
    """Build the adb and fastboot units that the selected Android.mk names."""
    port = Path(port)
    src = port / 'src'
    adb = make_modules(src / 'core/adb/Android.mk')
    fastboot = make_modules(src / 'core/fastboot/Android.mk')
    tools = port / 'platform-tools'
    # Android 10 introduced FastDeploy, dynamic partitions and the split-out
    # ext4 and USB diagnosis libraries.
    for target in ('libfastdeploy', 'libfsmgr', 'libext4'):
        omit_target(port, target)
    replace_sources(tools / 'adb.cmake', 'libadb', ['core/adb/' + name for name in adb['libadb']],
                    '    ${ADB_PROTO_SRC} ${ADB_PROTO_HDRS}\n')
    replace_sources(tools / 'adb.cmake', 'adb', ['core/adb/' + name for name in adb['adb']])
    replace_sources(port / 'lib/libdiagnoseusb.cmake', 'libdiagnoseusb',
                    ['core/adb/' + name for name in adb['libdiagnose_usb']])
    replace_sources(tools / 'fastboot.cmake', 'fastboot',
                    ['core/fastboot/' + name for name in fastboot['fastboot']])
    # Backport of AOSP's own guard: bionic has no group_member(3) or plugdev.
    diagnose = src / 'core/adb/diagnose_usb.cpp'
    if diagnose.is_file():
        diagnose.write_text(re.sub(r'(GetUdevProblem\(\) \{\n#if defined\(__linux__\))\n',
                                   r'\1 && !defined(__BIONIC__)\n', diagnose.read_text()))
    # bionic no longer declares major() and minor() through sys/types.h.
    for name, anchor in (('core/adb/client/usb_linux.cpp', '#include <sys/types.h>\n'),
                         ('core/adb/usb_linux.cpp', '#include <sys/types.h>\n')):
        unit = src / name
        if unit.is_file() and '<sys/sysmacros.h>' not in unit.read_text():
            unit.write_text(unit.read_text().replace(anchor, '#include <sys/sysmacros.h>\n' + anchor, 1))
    # Android 7's adb had no libusb backend and no mDNS discovery.
    linked = {library for module in make_modules(src / 'core/adb/Android.mk', 'LOCAL_STATIC_LIBRARIES').values()
              for library in module}
    for target in ('libusb', 'libmdnssd'):
        if target not in linked:
            omit_target(port, target)
    adapt_android7_headers(port)
    adapt_android7_core(port)
    adapt_android7_selinux(port, omit_target)
    adapt_android7_log_device(port)
    adapt_android7_e2fsprogs(port)
    # AOSP force-includes the same header for its device builds of these tools.
    for name in ('e2fsprogs', 'f2fs-tools'):
        cmake = tools / f'{name}.cmake'
        text = cmake.read_text()
        for target in re.findall(r'(?m)^add_(?:library|executable)\((\S+)', text):
            text += f'\ntarget_compile_options({target} PRIVATE "SHELL:-include sys/sysmacros.h")\n'
        cmake.write_text(text)
    # Android 7's protobuf 2.6 has no CMake project and nothing here uses it.
    if not any((src / 'protobuf' / name).is_file() for name in ('CMakeLists.txt', 'cmake/CMakeLists.txt')):
        for cmake in [port / 'CMakeLists.txt', *port.glob('*/*.cmake')]:
            cmake.write_text(re.sub(r'(?m)^(?:[ \t]*protobuf::\w+|add_subdirectory\(src/protobuf\b.*)\n', '',
                                    cmake.read_text()))
    # The Android.mk lists above are complete, and src/adb aliases core/adb.
    cmake = tools / 'adb.cmake'
    cmake.write_text(re.sub(r'(?m)^target_sources\(libadb PRIVATE \$\{SRC\}/adb/.*\)\n', '', cmake.read_text()))
    # Libraries that later releases split out have no sources here at all.
    for name in ('adb', 'e2fsprogs'):
        text = (tools / f'{name}.cmake').read_text()
        for target, body in re.findall(r'(?m)^add_(?:library|executable)\((\S+)([^)]*)\)', text):
            units = re.findall(r'\$\{SRC\}/(\S+)', body)
            if units and not any((src / unit).is_file() for unit in units):
                omit_target(port, target)
    # Several units the port lists as C++ were still C.
    for name in ('libsparse', 'libcutils'):
        cmake = port / f'lib/{name}.cmake'
        cmake.write_text(re.sub(
            r'\$\{SRC\}/(core/\w+/\w+)\.cpp',
            lambda match: '${SRC}/' + match[1] +
            ('.c' if (src / (match[1] + '.c')).is_file() and not (src / (match[1] + '.cpp')).is_file() else '.cpp'),
            cmake.read_text()))
    # Before Android 9 the loopback and other socket helpers had their own units.
    cutils = src / 'core/libcutils'
    cmake = port / 'lib/libcutils.cmake'
    sockets = [f'${{SRC}}/core/libcutils/{unit.name}' for unit in sorted(cutils.glob('socket_*_unix.c'))]
    sockets = [unit for unit in sockets if unit not in cmake.read_text()]
    if sockets:
        cmake.write_text(cmake.read_text() + '\ntarget_sources(libcutils PRIVATE\n    ' +
                         '\n    '.join(sockets) + ')\n')
    # Before 1.0.5 brotli's CMake project had no separate -static targets.
    brotli = src / 'brotli/CMakeLists.txt'
    if brotli.is_file() and '-static' not in brotli.read_text():
        cmake = tools / 'adb.cmake'
        cmake.write_text(re.sub(r'\b(brotli(?:common|dec|enc))-static\b', r'\1', cmake.read_text()))
    for target, name in (('libadb', 'ADB'), ('adb', 'ADB'), ('fastboot', 'FASTBOOT')):
        cmake = tools / ('fastboot.cmake' if target == 'fastboot' else 'adb.cmake')
        cmake.write_text(cmake.read_text() +
                         f'\ntarget_compile_definitions({target} PRIVATE {name}_VERSION="{version}" '
                         f'{name}_REVISION="{version}")\n')
    if (src / 'mkbootimg/bootimg.h').is_file():
        cmake = tools / 'fastboot.cmake'
        cmake.write_text(cmake.read_text() + 'target_include_directories(fastboot PRIVATE ${SRC}/mkbootimg)\n')
    adapt_fastboot_tmpfile(src / 'core/fastboot/fastboot.cpp')
    adapt_fastboot_filesystems(port)


def adapt_fastboot_tmpfile(source):
    """Honour TMPDIR: tmpfile(3) uses /data/local/tmp, which apps cannot write."""
    text = source.read_text()
    anchor = '#else\n\nstatic std::string make_temporary_directory() {\n    const char'
    if 'tmpfile()' not in text.partition('\n#else\n')[2]:  # the part before is for Windows
        return
    require(text.count(anchor) == 1, 'fastboot temporary file helpers have an unexpected layout')
    helper = '''#else

static FILE* tmpdir_tmpfile() {
    const char* tmpdir = getenv("TMPDIR");
    if (tmpdir == nullptr) return tmpfile();
    std::string path = std::string(tmpdir) + "/fastboot_XXXXXX";
    int fd = mkstemp(&path[0]);
    if (fd == -1) {
        fprintf(stderr, "Unable to create temporary file in %s: %s\\n", tmpdir, strerror(errno));
        exit(1);
    }
    unlink(path.c_str());
    return fdopen(fd, "w+b");
}
#define tmpfile tmpdir_tmpfile
'''
    source.write_text(text.replace(anchor, helper + anchor[len('#else\n'):]))


def adapt_pcre1(port):
    """Build Android 7's PCRE 8, which libselinux still used, from its Android.mk."""
    port = Path(port)
    pcre = port / 'src/pcre'
    if not (pcre / 'pcre.h').is_file() or not (pcre / 'Android.mk').is_file():
        return
    units = make_modules(pcre / 'Android.mk')['libpcre']
    (pcre / 'CMakeLists.txt').write_text(
        'add_library(pcre STATIC\n    ' + '\n    '.join(units) + ')\n'
        'target_compile_definitions(pcre PRIVATE HAVE_CONFIG_H)\n'
        'target_include_directories(pcre PUBLIC ${CMAKE_CURRENT_SOURCE_DIR} PRIVATE dist)\n')
    for cmake in port.glob('*/*.cmake'):
        text = cmake.read_text()
        cmake.write_text(re.sub(r'(?m)^([ \t]*)pcre2-8\b', r'\1pcre', text))
    cmake = port / 'lib/libselinux.cmake'
    text = re.sub(r'(?m)^[ \t]*-D(?:USE_PCRE2|PCRE2_CODE_UNIT_WIDTH=8)[ \t]*\n', '', cmake.read_text())
    cmake.write_text(text.replace('${SRC}/pcre/include', '${SRC}/pcre'))


def adapt_android7_headers(port):
    """Use the single header directories that Android 8 split per library."""
    port = Path(port)
    if (port / 'src/core/libcutils/include/cutils').is_dir():
        return
    root = port / 'CMakeLists.txt'
    text = root.read_text()
    anchor = 'add_subdirectory(lib)\n'
    require(text.count(anchor) == 1, 'CMakeLists.txt: no single lib subdirectory')
    root.write_text(text.replace(anchor, 'include_directories(${SRC}/core/include)\n' + anchor))


def adapt_android7_selinux(port, omit_target):
    """Build the older host libselinux against bionic."""
    port = Path(port)
    source = port / 'src/selinux/libselinux/src'
    procattr = source / 'procattr.c'
    text = procattr.read_text()
    fallback = 'static pid_t gettid(void)\n{\n\treturn syscall(__NR_gettid);\n}\n'
    if fallback not in text or (source / 'android').is_dir():
        return
    procattr.write_text(text.replace(fallback, '#include <unistd.h>\n'))
    # fastboot only looks up file labels. These two units administer a running
    # glibc system through interfaces that bionic does not have.
    cmake = port / 'lib/libselinux.cmake'
    cmake.write_text(re.sub(r'(?m)^.*/libselinux/src/(?:booleans|load_policy)\.c\n', '', cmake.read_text()))
    # Only FastDeploy, which arrived later, uses the resource library.
    omit_target(port, 'libandroidfw')


def adapt_android7_log_device(port):
    """Avoid bionic's overloaded open(2) and a second log level check."""
    unit = Path(port) / 'src/core/liblog/fake_log_device.c'
    if not unit.is_file():
        return
    text = unit.read_text()
    cast = '(int (*)(const char *pathName, int flags))open;'
    anchor = 'static void setRedirects()\n'
    if cast in text and anchor in text:
        helper = 'static int deviceOpen(const char *path, int flags)\n{\n    return open(path, flags);\n}\n\n'
        text = text.replace(cast, 'deviceOpen;').replace(anchor, helper + anchor)
        # The port also builds the device's log_is_loggable.c.
        text = re.sub(r'(?ms)^LIBLOG_ABI_PUBLIC int __android_log_is_loggable\(.*?^}\n',
                      lambda match: '#if !defined(__ANDROID__)\n' + match[0] + '#endif\n', text)
        unit.write_text(text)


def adapt_android7_core(port):
    """Adjust the Android 7 core libraries and clients to the current NDK."""
    port = Path(port)
    src = port / 'src'
    if not (src / 'core/libcutils/Android.mk').is_file():
        return
    cutils = make_modules(src / 'core/libcutils/Android.mk')['libcutils']
    replace_sources(port / 'lib/libcutils.cmake', 'libcutils', ['core/libcutils/' + name for name in cutils])
    edits = (
        # bionic rejects a creating open(2) without a mode; fs.c sets the real one afterwards.
        ('core/libcutils/fs.c', 'O_NOFOLLOW | O_RDONLY)', 'O_NOFOLLOW | O_RDONLY, 0600)'),
        # char16_t is a keyword in C++ only; C11 declares it in this header.
        ('core/include/cutils/jstring.h', '#include <stddef.h>\n', '#include <stddef.h>\n#include <uchar.h>\n'),
        # The NDK replaced the macros of this buffer size check.
        ('core/include/cutils/properties.h', '#if defined(__BIONIC_FORTIFY)\n',
         '#if defined(__BIONIC_FORTIFY) && defined(__errordecl)\n'),
        # bionic's C++ strchr keeps the constness of its argument.
        ('core/adb/sockets.cpp', "return strchr(service + prefix.length(), ':');",
         "return const_cast<char*>(strchr(service + prefix.length(), ':'));"),
        ('core/adb/sockets.cpp', "char* first_colon = strchr(service, ':');",
         "char* first_colon = const_cast<char*>(strchr(service, ':'));"))
    for name, old, new in edits:
        unit = src / name
        unit.write_text(unit.read_text().replace(old, new))
    # The NDK has no alarm driver header, and neither client reads the boot clock.
    utils = port / 'lib/libutils.cmake'
    if 'linux/android_alarm.h' in (src / 'core/libutils/SystemClock.cpp').read_text():
        utils.write_text(re.sub(r'(?m)^.*/libutils/SystemClock\.cpp\n', '', utils.read_text()))
    # Its googletest is not fetched; fastboot's headers only need this macro.
    production = src / 'googletest/googletest/include/gtest/gtest_prod.h'
    if not production.is_file():
        production.parent.mkdir(parents=True, exist_ok=True)
        production.write_text('#pragma once\n#define FRIEND_TEST(test_case_name, test_name) '
                              'friend class test_case_name##_##test_name##_Test\n')


def adapt_android7_e2fsprogs(port):
    """Take e2fsprogs targets from Android.mk when the tree has no config.h."""
    port = Path(port)
    root = port / 'src/e2fsprogs'
    if (root / 'lib/config.h').is_file():
        return
    libraries = (('lib/blkid', 'libext2_blkid'), ('lib/et', 'libext2_com_err'), ('lib/e2p', 'libext2_e2p'),
                 ('lib/uuid', 'libext2_uuid'), ('lib/ext2fs', 'libext2fs'), ('lib/quota', 'libext2_quota'),
                 ('e2fsck', 'libext2_profile'))
    text = ''
    for directory, target, module in [(directory, name, name + '-host') for directory, name in libraries] + [
            ('misc', 'mke2fs', 'mke2fs_host')]:
        make = root / directory / 'Android.mk'
        units = make_modules(make).get(module)
        require(units, f'e2fsprogs: no {module} sources')
        flags = make_modules(make, 'LOCAL_CFLAGS')[module]
        kind = 'add_executable(mke2fs' if target == 'mke2fs' else f'add_library({target} STATIC'
        text += kind + '\n' + ''.join(f'    ${{SRC}}/e2fsprogs/{directory}/{unit}\n' for unit in units) + ')\n'
        text += (f'target_compile_definitions({target} PRIVATE ' +
                 ' '.join(flag[2:] for flag in flags if flag.startswith('-D')) + ')\n'
                 f'target_include_directories({target} PRIVATE ${{SRC}}/e2fsprogs/lib ${{SRC}}/e2fsprogs/e2fsck)\n')
    text += ('target_link_libraries(mke2fs libext2_quota libext2_profile libext2fs libext2_blkid\n'
             '    libext2_uuid libext2_e2p libext2_com_err)\n')
    (port / 'platform-tools/e2fsprogs.cmake').write_text(text)


def blueprint_sources(path, module):
    """Return the common srcs of one Android.bp module."""
    text = Path(path).read_text(encoding='utf-8') if Path(path).is_file() else ''
    match = re.search(r'name: "' + re.escape(module) + r'",.*?\n    srcs: \[(.*?)\]', text, re.S)
    return re.findall(r'"([^"]+)"', match[1]) if match else []


def adapt_fastboot_filesystems(port):
    """Link the image generators that fastboot format used before Android 9."""
    src = port / 'src'
    generators = (src / 'core/fastboot/fs.cpp').read_text()
    text, libraries = '', []
    if 'make_f2fs_sparse_fd' in generators:
        # AOSP loads the formatter from a shared library beside fastboot. The
        # package ships only programs, so link the same units and make the
        # loader a no-op. f2fs_ioutils.c replaces the device access units.
        formatter = make_modules(src / 'f2fs-tools/Android.mk')['libf2fs_fmt_host']
        units = ['f2fs-tools/' + name for name in formatter if name != 'mkfs/f2fs_format_utils.c']
        units += ['extras/f2fs_utils/f2fs_utils.c', 'extras/f2fs_utils/f2fs_ioutils.c']
        loader = src / 'extras/f2fs_utils/f2fs_static.c'
        loader.write_text('int dlopenf2fs(void) { return 0; }\n')
        units.append('extras/f2fs_utils/f2fs_static.c')
        # Android 8.1's wrapper leaves the device size unset, so every volume is
        # "not sufficient" and fastboot flashes an empty image.
        wrapper = src / 'extras/f2fs_utils/f2fs_utils.c'
        wrapper_text = wrapper.read_text()
        if 'c.start_sector = 0;' in wrapper_text and 'c.devices[0].total_sectors' not in wrapper_text:
            wrapper.write_text(wrapper_text.replace(
                'c.start_sector = 0;', 'c.start_sector = 0;\n\tc.devices[0].total_sectors = c.total_sectors;'))
        # The formatter also moved to whole-block writes, which the sparse
        # writer still rejected.
        writer = src / 'extras/f2fs_utils/f2fs_ioutils.c'
        writer.write_text(re.sub(
            r'(int dev_write_block\(void \*buf, __u64 blk_addr\)\n\{\n)\tassert\(false\);[^\n]*\n\treturn 0;\n',
            r'\1\treturn dev_write(buf, blk_addr << F2FS_BLKSIZE_BITS, F2FS_BLKSIZE);\n', writer.read_text()))
        # -fcommon: both utility units tentatively define the shared globals.
        text += ('\nadd_library(libfastboot_f2fs STATIC\n' +
                 ''.join('    ${SRC}/' + unit + '\n' for unit in units) + ')\n'
                 'target_compile_definitions(libfastboot_f2fs PRIVATE ${DEFINITIONS})\n'
                 'target_compile_options(libfastboot_f2fs PRIVATE -fcommon "SHELL:-include sys/sysmacros.h")\n'
                 'target_include_directories(libfastboot_f2fs PRIVATE ${INCLUDES}\n'
                 '    ${SRC}/f2fs-tools/mkfs ${SRC}/extras/f2fs_utils ${SRC}/selinux/libselinux/include)\n'
                 'target_link_libraries(libfastboot_f2fs libext2_uuid libsparse libselinux z)\n')
        libraries.append('libfastboot_f2fs')
    if 'make_ext4fs_sparse_fd' in generators:
        utils = src / 'extras/ext4_utils'
        units = blueprint_sources(utils / 'Android.bp', 'libext4_utils')
        if not units:
            units = make_modules(utils / 'Android.mk')['libext4_utils_host']
        text += ('\nadd_library(libfastboot_ext4 STATIC\n' +
                 ''.join('    ${SRC}/extras/ext4_utils/' + unit + '\n' for unit in units) + ')\n'
                 'target_compile_options(libfastboot_ext4 PRIVATE -fno-strict-aliasing)\n'
                 'target_include_directories(libfastboot_ext4 PRIVATE ${SRC}/extras/ext4_utils\n'
                 '    ${SRC}/extras/ext4_utils/include ${SRC}/core/include ${SRC}/core/libcutils/include\n'
                 '    ${SRC}/core/libsparse/include ${SRC}/selinux/libselinux/include)\n'
                 'target_link_libraries(libfastboot_ext4 libsparse libselinux z)\n'
                 'target_include_directories(libfastboot_ext4 INTERFACE ${SRC}/extras/ext4_utils)\n')
        libraries.append('libfastboot_ext4')
    cmake = port / 'platform-tools/f2fs-tools.cmake'
    cmake.write_text(cmake.read_text() + text)
    if libraries:
        cmake = port / 'platform-tools/fastboot.cmake'
        cmake.write_text(cmake.read_text() + f'\ntarget_link_libraries(fastboot {" ".join(libraries)})\n')
