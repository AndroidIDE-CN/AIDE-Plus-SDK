from pathlib import Path
import re
import concurrent.futures
import subprocess

from .. import API, require


def prepare(src, major):
    def change(rel, before, after):
        path = src / rel
        if path.is_file():
            text = path.read_text(encoding='utf-8')
            if before in text:
                path.write_text(text.replace(before, after), encoding='utf-8', newline='\n')
    change('core/libziparchive/zip_archive.cc', '#include <JNIHelp.h>', '#include <unistd.h>')
    change('dalvik/libdex/SysUtil.cpp', '#include <JNIHelp.h>', '#include <unistd.h>')
    change('dalvik/libdex/SysUtil.cpp', '#include <nativehelper/JNIHelp.h>', '#include <unistd.h>')
    change('base/tools/aapt/ResourceIdCache.cpp', '= hash(hashedName)', '= ::hash(hashedName)')
    if major >= 26:
        # Protobuf 2.6's comparator predates C++11's const-invocable requirement
        # for ordered containers used by the host protoc build.
        change('protobuf/src/google/protobuf/compiler/java/java_file.cc',
               'bool operator ()(const FieldDescriptor* f1, const FieldDescriptor* f2) {',
               'bool operator ()(const FieldDescriptor* f1, const FieldDescriptor* f2) const {')
        # The old CMake port omitted the bundled javamicro backend even though
        # protoc's main registers it. Build its AOSP sources into libprotoc.
        change('protobuf/cmake/libprotoc.cmake', 'add_library(libprotoc ${protobuf_SHARED_OR_STATIC}',
               'file(GLOB javamicro_files ${protobuf_source_dir}/src/google/protobuf/compiler/javamicro/*.cc)\n'
               'list(APPEND libprotoc_files ${javamicro_files})\n'
               'add_library(libprotoc ${protobuf_SHARED_OR_STATIC}')
    # safe-iop checks the operand widths before doing checked arithmetic.
    change('dalvik/libdex/DexDataMap.cpp', 'safe_mul(&size, maxCount, sizeof',
           'safe_mul(&size, size_t(maxCount), sizeof')
    change('dalvik/libdex/DexSwapVerify.cpp', 'safe_mul(NULL, (_count), (_elemSize))',
           'safe_mul(NULL, size_t(_count), size_t(_elemSize))')
    if major >= 26:
        # The platform's log_read header deliberately undefines __unused
        # before including fcntl.h; API 28 fortify declarations require it.
        change('core/liblog/include/log/log_read.h',
               '#ifdef __unused\n#define __unused_defined __unused\n#undef __unused\n#endif\n\n#include <fcntl.h>',
               '#include <fcntl.h>')
        change('core/libutils/RefBase.cpp', '#define DEBUG_REFS_CALLSTACK_ENABLED    1',
               '#define DEBUG_REFS_CALLSTACK_ENABLED    0')
        change('core/libutils/misc.cpp', '#if defined(__ANDROID__)\n#include <dlfcn.h>\n#include <vndksupport/linker.h>\n#endif',
               '#if defined(__ANDROID__)\n#include <dlfcn.h>\n'
               '#if __has_include(<vndksupport/linker.h>)\n#include <vndksupport/linker.h>\n#endif\n#endif')
        change('core/libutils/misc.cpp', '#if defined(__ANDROID__)\nvoid (*get_report_sysprop_change_func())()',
               '#if defined(__ANDROID__) && __ANDROID_API__ >= 29\nvoid (*get_report_sysprop_change_func())()')
        marker = 'void report_sysprop_change() {\n    do_report_sysprop_change();\n\n#if defined(__ANDROID__)'
        change('core/libutils/misc.cpp', marker,
               marker.replace('#if defined(__ANDROID__)', '#if defined(__ANDROID__) && __ANDROID_API__ >= 29'))
    if major >= 24:
        # glr.cc is always pure with Bison 3.8. Route platform-only event
        # logging to the public NDK liblog API and keep all error paths.
        change('aidl/aidl_language_y.yy', '%pure-parser', '')
        # Bison 3.8 counts locations in int; AIDL stores them as unsigned.
        for point in ('begin', 'end'):
            for field in ('line', 'column'):
                change('aidl/aidl_language_y.yy', f'.{field} = l.{point}.{field},',
                       f'.{field} = static_cast<unsigned int>(l.{point}.{field}),')
        grammar = src / 'aidl/aidl_language_y.yy'
        if grammar.exists() and 'glr.cc' in grammar.read_text():
            change('aidl/aidl_language_l.ll', '#include "aidl_language_y.h"',
                   '#include "aidl_language_y.h"\n#define YYSTYPE yy::parser::semantic_type\n'
                   '#define YYLTYPE yy::parser::location_type')
        for header in (src / 'aidl').glob('*.h'):
            text = header.read_text()
            if 'gtest/gtest_prod.h' in text:
                header.write_text(re.sub(r'^\s*FRIEND_TEST\([^;]+;', '',
                                  text.replace('#include <gtest/gtest_prod.h>', ''), flags=re.M))
        change('core/libutils/Threads.cpp', '#if defined(__ANDROID__)', '#if defined(HAVE_ANDROID_OS)')
    # Marshmallow maintenance tags also inline the platform-only event API.
    # Preserve the message using the NDK's public log API on Android hosts.
    for header in ('core/include/log/log.h', 'core/liblog/include/log/log.h',
                   'core/liblog/include/log/log_safetynet.h'):
        change(header, '__android_log_error_write(tag, subTag, -1, NULL, 0)',
               '__android_log_print(ANDROID_LOG_ERROR, "SDK", "%d: %s", tag, subTag)')
    if major == 21:
        # In pre-C++11 libutils char16_t was a typedef for uint16_t. Keep
        # the private UTF-16 interfaces consistent with NDK libc++.
        for folder in ['base/include/androidfw', 'base/libs/androidfw', 'base/tools/aapt', 'base/tools/split-select']:
            for p in (src / folder).glob('*'):
                if p.suffix in ('.h', '.cpp'):
                    text = p.read_text(encoding='utf-8')
                    text = re.sub(r'\buint16_t(\s*\*)', r'char16_t\1', text)
                    p.write_text(text, encoding='utf-8', newline='\n')
        change('base/libs/androidfw/ResourceTypes.cpp', 'char16_t* outEntryId', 'uint16_t* outEntryId')


def legacy_sources(src, tag, major, fetch):
    projects = {
        'base': ('frameworks/base', ['tools/aapt', 'tools/aidl', 'tools/split-select', 'tools/aapt2',
                                     'libs/androidfw', 'include/androidfw']),
        'core': ('system/core', ['include', 'libutils', 'libcutils', 'liblog', 'libziparchive', 'base', 'libsystem/include', 'libbacktrace']),
        'build': ('build', ['tools/zipalign']), 'development': ('development', ['sdk']),
        'native': ('frameworks/native', ['include', 'libs/utils', 'libs/binder/include']),
        'dalvik': ('dalvik', ['dexdump', 'libdex', 'vm']),
    }
    for name in ('libpng', 'expat', 'zopfli'):
        projects[name] = ('external/' + name, [])
    if major <= 28:
        projects['safe-iop'] = ('external/safe-iop', [])
    if major >= 24:
        projects['aidl'] = ('system/tools/aidl', [])
    if major >= 26:
        projects['protobuf'] = ('external/protobuf', [])
        projects['art'] = ('art', ['libartbase', 'libdexfile', 'dexdump', 'runtime'])
    def project(item):
        name, (path, sparse) = item
        url = 'https://android.googlesource.com/platform/' + path
        refs = subprocess.check_output(['git', 'ls-remote', '--tags', '--refs', url], text=True)
        available = [line.split('refs/tags/', 1)[1] for line in refs.splitlines()
                     if 'refs/tags/' in line]
        selected = tag if tag in available else None
        if selected is None:
            parsed = re.fullmatch(r'android-(\d+)\.(\d+)\.(\d+)_r\d+', tag)
            require(parsed, f'invalid AOSP tag {tag}')
            target = tuple(map(int, parsed.groups()))
            tagged = []
            for candidate in available:
                match = re.fullmatch(r'android-(\d+)\.(\d+)\.(\d+)_r\d+', candidate)
                key = tuple(map(int, match.groups())) if match else ()
                if key and key[0] == target[0] and key[:3] <= target[:3]:
                    tagged.append((key, candidate))
            require(tagged, f'{name}: no compatible AOSP tag for {tag}')
            selected = max(tagged)[1]
        sha = fetch(url, src / name, 'refs/tags/' + selected, sparse)
        return 'src/' + name, {'url': url, 'commit': sha, 'tag': selected}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        return dict(pool.map(project, projects.items()))


def build_legacy(work, lock, ndk, jobs):
    src = work / 'port/src'
    prepare(src, lock['api'])
    protoc = None
    if 'aapt2' in lock['native']:
        proto = src / 'protobuf'
        proto_root = proto if (proto / 'CMakeLists.txt').is_file() else proto / 'cmake'
        host = work / 'host'
        subprocess.run(['cmake', '-G', 'Ninja', '-S', proto_root, '-B', host,
                        '-Dprotobuf_BUILD_TESTS=OFF', '-Dprotobuf_BUILD_SHARED_LIBS=OFF',
                        '-Dprotobuf_INSTALL=OFF', f'-DCMAKE_CXX_FLAGS=-I{proto}/config -O1'], check=True)
        subprocess.run(['cmake', '--build', host, '--target', 'protoc', '-j', jobs], check=True)
        protoc = host / 'protoc'
    build = work / 'target'
    flags = f'-ffile-prefix-map={work}=.'
    configure = ['cmake', '-G', 'Ninja', '-S', Path(__file__).parent, '-B', build,
                 '-DCMAKE_BUILD_TYPE=MinSizeRel', f'-DSRC={src}', f"-DSDK_VERSION={lock['version']}",
                 f"-DSDK_API={lock['api']}", '-DSDK_TOOLS=' + ';'.join(lock['native']),
                 f'-DCMAKE_TOOLCHAIN_FILE={ndk}/build/cmake/android.toolchain.cmake',
                 '-DANDROID_ABI=arm64-v8a', f'-DANDROID_PLATFORM=android-{API}', '-DANDROID_STL=c++_static',
                 f'-DCMAKE_C_FLAGS={flags}', f'-DCMAKE_CXX_FLAGS={flags}']
    if protoc:
        configure.append(f'-DPROTOC_PATH={protoc}')
    subprocess.run(configure, check=True)
    subprocess.run(['cmake', '--build', build, '-j', jobs, '--target', *lock['native']], check=True)
