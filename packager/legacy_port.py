"""Source-layout corrections for the Android 8 and 9 standalone SDK ports."""
import re
from pathlib import Path


def adapt_png_neon(port):
    """Do not reference libpng ARM assembly omitted from this CMake port."""
    port = Path(port)
    root = port / 'CMakeLists.txt'
    text = root.read_text()
    rule = ('if(TARGET png_static)' + chr(10) +
            'target_compile_definitions(png_static PRIVATE PNG_ARM_NEON_OPT=0)' + chr(10) +
            'endif()')
    if rule not in text:
        root.write_text(text + chr(10) + rule + chr(10))


def adapt_c_package_list_parser(port):
    """Android 10 and older ship libpackagelistparser as C, not C++."""
    port = Path(port)
    parser = port / 'lib/libpackagelistparser.cmake'
    if parser.is_file() and (port / 'src/core/libpackagelistparser/packagelistparser.c').is_file():
        parser.write_text(parser.read_text().replace('packagelistparser.cpp', 'packagelistparser.c'))


def adapt_protobuf_target_names(port):
    """Provide the protobuf:: names that older Protobuf CMake files don't define."""
    root = Path(port) / 'CMakeLists.txt'
    text = root.read_text()
    aliases = '\n'.join(
        'if(TARGET ' + name + ' AND NOT TARGET protobuf::' + name + ')\n'
        'add_library(protobuf::' + name + ' ALIAS ' + name + ')\nendif()'
        for name in ('libprotoc', 'libprotobuf', 'libprotobuf-lite'))
    anchor = 'add_subdirectory(src/protobuf/cmake EXCLUDE_FROM_ALL)'
    if aliases not in text and anchor in text:
        root.write_text(text.replace(anchor, anchor + '\n' + aliases))


def adapt_c_atomic_log_reader(port):
    """Build Android 10 and older liblog as C++17.

    It default-constructs a union that holds an atomic_int, which C++20 deletes.
    """
    port = Path(port)
    cmake = port / 'lib/liblog.cmake'
    header = port / 'src/logging/liblog/logger.h'
    rule = 'set_target_properties(liblog PROPERTIES CXX_STANDARD 17)'
    if (cmake.is_file() and header.is_file() and 'atomic_int sock;' in header.read_text() and
            rule not in cmake.read_text()):
        cmake.write_text(cmake.read_text() + '\n' + rule + '\n')


def adapt_pre30_build_tools(port, omit_target):
    port = Path(port)
    src = port / 'src'
    adapt_c_package_list_parser(port)
    adapt_protobuf_target_names(port)
    adapt_c_atomic_log_reader(port)
    # Android 8 to 10 headers predate two interfaces removed from current NDK
    # libc++/bionic. Keep the source behavior while providing their current
    # spellings for the standalone cross build.
    # Android 7 kept the headers of all core libraries in one directory.
    for directory in ('core/libcutils/include', 'core/include'):
        properties = src / directory / 'cutils/properties.h'
        if not properties.is_file():
            continue
        text = properties.read_text()
        anchor = '#include <stdint.h>\n'
        compatibility = ('\n#ifndef __RENAME_CLANG\n'
                         '#define __RENAME_CLANG(name) __asm__(#name)\n'
                         '#endif\n')
        if '__RENAME_CLANG(name)' not in text and anchor in text:
            properties.write_text(text.replace(anchor, anchor + compatibility, 1))
    event_tags = src / 'core/liblog/event_tag_map.cpp'
    if event_tags.is_file():
        text = event_tags.read_text()
        text = text.replace('<experimental/string_view>', '<string_view>')
        text = text.replace('std::experimental::string_view', 'std::string_view')
        event_tags.write_text(text)
    log_bp = src / 'core/liblog/Android.bp'
    log_cmake = port / 'lib/liblog.cmake'
    if log_bp.is_file() and log_cmake.is_file():
        bp = log_bp.read_text()
        sources = []
        for name in ('liblog_sources', 'liblog_host_sources', 'liblog_target_sources'):
            block = re.search(r'(?ms)^' + re.escape(name) + r'\s*=\s*\[(.*?)\]', bp)
            if block:
                sources.extend(re.findall(r'"([^"\n]+)"', block[1]))
        paths = ['$' + '{SRC}/core/liblog/' + name for name in sources]
        text = log_cmake.read_text()
        for name in ('event_tag_map.cpp', 'log_time.cpp'):
            text = text.replace('    ${SRC}/logging/liblog/' + name + chr(10), '')
        # On Android 10 the port's own names already resolve to these files.
        # Compare whole entries: Android 9's logger_write.c is not logger_write.cpp.
        listed = set(text.split())
        missing_paths = [path for path in paths if path not in listed and
                         path.replace('/core/liblog/', '/logging/liblog/') not in listed]
        if missing_paths:
            text += chr(10) + 'target_sources(liblog PRIVATE' + chr(10)
            text += ''.join('    ' + path + chr(10) for path in missing_paths) + ')' + chr(10)
        include = '${SRC}/core/liblog/include'
        if include not in text:
            text += chr(10) + 'target_include_directories(liblog PRIVATE ' + include + ')' + chr(10)
        if '-fcommon' not in text:
            text += chr(10) + 'target_compile_options(liblog PRIVATE -fcommon)' + chr(10)
        if 'PAGE_SIZE=4096' not in text:
            text += chr(10) + 'target_compile_definitions(liblog PRIVATE PAGE_SIZE=4096)' + chr(10)
        log_cmake.write_text(text)
    for fake_log in (src / 'core/liblog').glob('fake_log_device.c*'):
        text = fake_log.read_text()
        anchor = 'static void setRedirects() {'
        wrapper = ('static int openRedirect(const char* pathName, int flags) {' + chr(10) +
                   '  return open(pathName, flags);' + chr(10) + '}' + chr(10) + chr(10))
        old = 'redirectOpen = (int (*)(const char* pathName, int flags))open;'
        if old in text and 'static int openRedirect(' not in text:
            text = text.replace(anchor, wrapper + anchor, 1)
            text = text.replace(old, 'redirectOpen = openRedirect;')
        if '#if !defined(__ANDROID__)' not in text:
            functions = re.compile(
                r'(?ms)^(?:LIBLOG_ABI_PUBLIC )?int __android_log_is_loggable\(.*?^}\n\n'
                r'(?:LIBLOG_ABI_PUBLIC )?int __android_log_is_loggable_len\(.*?^}\n\n'
                r'(?:LIBLOG_ABI_PRIVATE )?int __android_log_is_debuggable\(\) \{.*?^}')
            match = functions.search(text)
            if match:
                text = (text[:match.start()] + '#if !defined(__ANDROID__)\n' + match.group(0) +
                        '\n#endif' + text[match.end():])
        fake_log.write_text(text)
    libcutils_bp = src / 'core/libcutils/Android.bp'
    trace = src / 'core/libcutils/trace-host.c'
    libcutils_cmake = port / 'lib/libcutils.cmake'
    if libcutils_bp.is_file() and trace.is_file() and libcutils_cmake.is_file():
        text = libcutils_cmake.read_text()
        source = '${SRC}/core/libcutils/trace-host.c'
        if source not in text:
            text += chr(10) + 'target_sources(libcutils PRIVATE ' + source + ')' + chr(10)
        libcutils_cmake.write_text(text)
    utils = port / 'lib/libutils.cmake'
    if utils.is_file():
        text = utils.read_text()
        anchor = '    ${SRC}/core/libutils/include\n'
        if '${SRC}/safe-iop/include' not in text and anchor in text:
            utils.write_text(text.replace(anchor, anchor + '    ${SRC}/safe-iop/include\n', 1))
    androidfw = port / 'lib/libandroidfw.cmake'
    if androidfw.is_file():
        text = androidfw.read_text()
        anchor = '    ${SRC}/base/libs/androidfw/include\n'
        if '${SRC}/core/include' not in text and anchor in text:
            androidfw.write_text(text.replace(anchor, anchor + '    ${SRC}/core/include\n', 1))
    ziparchive = port / 'lib/libziparchive.cmake'
    if ziparchive.is_file():
        text = ziparchive.read_text()
        anchor = 'target_include_directories(libziparchive PRIVATE'
        additions = ('${SRC}/core/include', '${SRC}/core/libutils/include')
        if anchor in text:
            for include in additions:
                if include not in text:
                    text = text.replace(anchor, anchor + chr(10) + '    ' + include, 1)
                    anchor = 'target_include_directories(libziparchive PRIVATE'
        rule = 'set_target_properties(libziparchive PROPERTIES CXX_STANDARD 17)'
        if rule not in text:
            text += chr(10) + rule + chr(10)
        ziparchive.write_text(text)
    for name in ('build-tools/aapt.cmake', 'build-tools/aapt2.cmake'):
        cmake = port / name
        if cmake.is_file():
            text = cmake.read_text()
            include = '${SRC}/core/include'
            if include not in text and 'set(INCLUDES' in text:
                text = text.replace('set(INCLUDES', 'set(INCLUDES' + chr(10) + '    ' + include, 1)
                cmake.write_text(text)
    zipalign = port / 'build-tools/zipalign.cmake'
    if zipalign.is_file():
        text = zipalign.read_text()
        anchor = 'target_include_directories(zipalign PRIVATE'
        if anchor in text:
            for include in ('${SRC}/core/include',
                            '${SRC}/base/libs/androidfw/include'):
                if include not in text:
                    text = text.replace(anchor, anchor + chr(10) + '    ' + include, 1)
            zipalign.write_text(text)
        text = zipalign.read_text()
        anchor = 'target_link_libraries(zipalign'
        if '    libandroidfw' not in text and anchor in text:
            zipalign.write_text(text.replace(anchor, anchor + chr(10) + '    libandroidfw', 1))
    aidl = port / 'build-tools/aidl.cmake'
    if aidl.is_file():
        text = aidl.read_text()
        include = '${SRC}/aidl'
        anchor = 'target_include_directories(aidl PRIVATE'
        start = text.find(anchor)
        end = text.find(')', start) if start >= 0 else -1
        if start >= 0 and end >= 0 and include not in text[start:end]:
            text = text.replace(anchor, anchor + chr(10) + '    ' + include, 1)
        if 'target_link_libraries(aidl' in text:
            text = ''.join(line for line in text.splitlines(True) if line.strip() != 'gmock')
        aidl.write_text(text)
    root = port / 'CMakeLists.txt'
    text = root.read_text()
    variable = '$' + '{CMAKE_ASM_FLAGS}'
    include = 'set(CMAKE_ASM_FLAGS "' + variable + ' -march=armv8-a+crypto")'
    anchor = 'add_subdirectory(src/boringssl/src EXCLUDE_FROM_ALL)'
    if include not in text and anchor in text:
        root.write_text(text.replace(anchor, include + '\n' + anchor))
    jsoncpp_alias = ('if(TARGET jsoncpp_lib AND NOT TARGET jsoncpp_static)' + chr(10) +
                    'add_library(jsoncpp_static ALIAS jsoncpp_lib)' + chr(10) + 'endif()')
    text = root.read_text()
    anchor = 'add_subdirectory(src/jsoncpp EXCLUDE_FROM_ALL)'
    if jsoncpp_alias not in text and anchor in text:
        root.write_text(text.replace(anchor, anchor + chr(10) + jsoncpp_alias))
    # These modern host support libraries are not used by the old resource tools.
    for target, source in (('libsparse', 'core/libsparse/sparse.cpp'),
                           ('libbuildversion', 'soong/cc/libbuildversion/libbuildversion.cpp'),
                           ('libdiagnoseusb', 'core/diagnose_usb/diagnose_usb.cpp')):
        cmake = port / 'lib' / (target + '.cmake')
        listed = re.findall(r'\$\{SRC\}/(\S+\.(?:c|cpp))\b', cmake.read_text()) if cmake.is_file() else []
        if not any((src / name).is_file() for name in [source, *listed]):
            omit_target(port, target)
    # tinyxml2 6.0 (Android 9) installs an export that is empty, and therefore
    # an error, unless one of its two library variants is enabled.
    tinyxml = src / 'tinyxml2/CMakeLists.txt'
    if tinyxml.is_file():
        tinyxml.write_text(tinyxml.read_text().replace(
            'option(BUILD_STATIC_LIBS "build as static library" OFF)',
            'option(BUILD_STATIC_LIBS "build as static library" ON)'))
    # The Android 8 to 10 SDK dexdump is the Dalvik reader. ART calls its
    # separate executable dexdump2.
    if (src / 'dalvik/dexdump/DexDump.cpp').is_file():
        from .legacy import prepare
        prepare(src, 26)
        cmake = port / 'build-tools/dexdump.cmake'
        cmake.write_text('''file(GLOB AIDE_DALVIK_DEX_SOURCES @SRC@/dalvik/libdex/*.cpp)
add_executable(dexdump @DEX_SOURCES@ @SRC@/dalvik/dexdump/DexDump.cpp)
target_include_directories(dexdump PRIVATE
    @SRC@/dalvik @SRC@/safe-iop/include @SRC@/core/include
    @SRC@/core/libutils/include @SRC@/libbase/include
    @SRC@/logging/liblog/include @SRC@/libziparchive/include)
target_compile_definitions(dexdump PRIVATE HAVE_STRLCPY HAVE_MMAP HAVE_POSIX_FILEMAP)
target_link_libraries(dexdump PRIVATE libbase libutils libziparchive log z dl)
set_target_properties(dexdump PROPERTIES CXX_STANDARD 14)
'''.replace('@SRC@', '$' + '{SRC}').replace('@DEX_SOURCES@', '$' + '{AIDE_DALVIK_DEX_SOURCES}'),
                         encoding='utf-8', newline='\n')
        for target in ('libartbase', 'libartpalette', 'libdexfile'):
            omit_target(port, target)
