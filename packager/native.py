"""Fetch selected AOSP projects and configure the standalone CMake port."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

from . import API, CONFIG, TOOLS, require, write_json
from .batch import platform_versions
from .build import _audit_official_native_inventory
from .sdk import _fetch
from .sources import (ANDROID, PLATFORM, LEVELS, api_levels, candidates, nearest, nearest_project_tag,
                      page, revision, TEMPLATES, version_key)
from .upstream import get_official_package, repository_packages

PORT = 'https://github.com/lzhiyong/android-sdk-tools.git'
LITE_SHA = {
    '3.21.12': 'cf678ab3fbc992f4b4654a86c03557c21904d635202b67688fcb2eca442c2d40',
    '3.25.8': '918bcc959cc0f5cb58798cec347a15d41cee9a1b8101c352954fd18d44e2e1c7',
    '4.33.5': 'ece36ddd43e05288257566417a6225fbda08b01ecdc81be1ff9627803c87b22f',
}


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def replace_port_rule(port, name, old, new):
    path = Path(port) / name
    text = path.read_text()
    if old in text:
        path.write_text(text.replace(old, new))
    else:
        require(new in text, f'{name}: missing port rule {old}')


def adapt_legacy_android_mk_projects(src):
    """Give old Android.mk-only expat and tinyxml2 trees standalone CMake targets."""
    src = Path(src)
    variable = '$' + '{CMAKE_CURRENT_SOURCE_DIR}'
    for project, target, include in (('expat', 'expat', 'lib'),
                                     ('tinyxml2', 'tinyxml2', '.')):
        directory = src / project
        cmake = directory / 'CMakeLists.txt'
        if cmake.is_file():
            continue
        bp = directory / 'Android.bp'
        make = directory / 'Android.mk'
        require(bp.is_file() or make.is_file(), f'{project}: no CMakeLists.txt, Android.bp or Android.mk')
        if bp.is_file():
            text = bp.read_text(encoding='utf-8')
            match = re.search(r'\bsrcs\s*:\s*\[(.*?)\]', text, re.S)
            require(match is not None, f'{project}: Android.bp has no source list')
            sources = re.findall(r'"([^"\n]+\.(?:c|cc|cpp))"', match[1])
        else:
            from .legacy_platform import make_modules
            sources = make_modules(make).get('lib' + project)
        require(sources and all((directory / name).is_file() for name in sources),
                f'{project}: source list is incomplete')
        content = f'add_library({target} STATIC\n'
        content += ''.join('    ' + variable + '/' + name + '\n' for name in sources)
        content += ')\n' + 'target_include_directories(' + target + ' PUBLIC ' + variable + '/' + include + ')\n'
        if project == 'expat':
            content += 'target_include_directories(expat PRIVATE ' + variable + ')\n'
            content += 'target_compile_definitions(expat PRIVATE HAVE_EXPAT_CONFIG_H)\n'
        cmake.write_text(content, encoding='utf-8', newline='\n')


def git(directory, *args):
    return subprocess.check_output(['git', '-C', directory, *args], text=True).strip()


def fetch(url, dest, ref, sparse=()):
    dest.mkdir(exist_ok=True, parents=True)
    if not (dest / '.git').is_dir():
        git(dest, 'init', '-q')
        git(dest, 'remote', 'add', 'origin', url)
    require(git(dest, 'remote', 'get-url', 'origin') == url, f'unexpected origin {dest}')
    for attempt in range(3):
        try:
            args = ['--filter=blob:none'] if sparse else []
            git(dest, 'fetch', '-q', '--no-tags', '--depth=1', *args, 'origin', ref)
            if sparse:
                git(dest, 'sparse-checkout', 'set', *sparse)
            git(dest, 'checkout', '-q', '--detach', 'FETCH_HEAD')
            commit = git(dest, 'rev-parse', 'HEAD')
            require(commit == git(dest, 'rev-parse', 'FETCH_HEAD^{commit}'), 'checkout mismatch')
            if re.fullmatch('[0-9a-f]{40}', ref):
                require(commit == ref, 'pinned commit changed')
            print(dest.name, ref, commit, flush=True)
            return commit
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(10 * (attempt + 1))


def optional_project_reason(path, kind, api, major):
    """Return why a project from the modern CMake port is outside this build."""
    if path == 'src/avb' and api < 26:
        return f'fastboot predates Android Verified Boot headers at API {api}'
    if kind == 'build-tools' and path in ('src/openscreen', 'src/mdnsresponder', 'src/libusb'):
        return 'platform-tools-only project omitted from a build-tools build'
    if path in ('src/openscreen', 'src/abseil-cpp'):
        if api < 31 or (kind == 'build-tools' and major < 36):
            return f'not used by the {kind} CMake targets at API {api}'
    if path == 'src/fmtlib' and api < 31:
        return f'not used by the selected legacy source targets at API {api}'
    if path == 'src/incremental_delivery' and api < 30:
        return f'not used by the selected legacy source targets at API {api}'
    if kind == 'platform-tools' and path == 'src/zstd' and api < 30:
        return f'not present in platform-tools targets at API {api}'
    if kind == 'platform-tools' and path in ('src/brotli', 'src/googletest') and api < 26:
        return f'not present in platform-tools targets at API {api}'
    return None


def selected_source_projects(records, kind):
    """Keep only projects needed by this package kind."""
    if kind == 'build-tools':
        # fastboot's boot image inspection uses these AVB format constants.
        # Build-tools has no fastboot target, so it does not need the project.
        return [record for record in records if record['path'] != 'src/avb']
    return list(records)


def sources(work, port, kind, tag, pin, api):
    fetch(PORT, port, pin)
    manifest = port / ('repository.json' if (port / 'repository.json').exists() else 'repos.json')
    levels = api_levels(page(LEVELS))
    aliases = {
        'src/libbase': ('src/core', 'base'),
        'src/logging': ('src/core', 'liblog'),
        'src/libziparchive': ('src/core', 'libziparchive'),
        'src/unwinding': ('src/core', 'libbacktrace'),
        'src/adb': ('src/core', 'adb'),
        'src/mkbootimg': ('src/core', 'mkbootimg'),
    }
    def project(rec):
        path = rec['path']
        sparse = {'src/base': ['libs/androidfw', 'tools/aapt', 'tools/aapt2', 'tools/split-select', 'cmds/idmap2'],
                  'src/art': ['libartbase', 'libdexfile', 'libdexfile_support', 'dexdump', 'runtime', 'tools/veridex', 'libartpalette'],
                  'src/extras': ['ext4_utils', 'f2fs_utils'],
                  'src/development': ['sdk', 'tools/etc1tool'], 'src/soong': ['cc/libbuildversion']}.get(path, [])
        url = rec['url']
        require(url.startswith('https://android.googlesource.com/platform/') or url == 'https://github.com/madler/zlib', url)
        ref = rec.get('branch', tag)
        require(ref == tag or (url.endswith('/zlib') and ref == 'v1.3.1'), ref)
        if reason := optional_project_reason(path, kind, api, api):
            project_name = path.removeprefix('src/')
            return path, {'url': url, 'tag': ref, 'commit': '', 'omitted': reason,
                          'omittedProject': project_name}
        selected = ref
        if ANDROID.fullmatch(ref) or PLATFORM.fullmatch(ref):
            refs = subprocess.check_output(['git', 'ls-remote', '--tags', '--refs', url], text=True)
            available = {line.split('refs/tags/', 1)[1] for line in refs.splitlines()
                         if 'refs/tags/' in line}
            selected = nearest_project_tag(ref, available, levels)
            if selected not in available and path in aliases:
                return path, {'url': url, 'tag': selected, 'commit': '', 'alias': aliases[path]}
            if selected not in available and (reason := optional_project_reason(
                    path, kind, api, api)):
                return path, {'url': url, 'tag': selected, 'commit': '', 'omitted': reason,
                              'omittedProject': path.removeprefix('src/')}
        sha = fetch(url, port / path, 'refs/tags/' + selected, sparse)
        return path, {'url': url, 'commit': sha, 'tag': selected}
    records = selected_source_projects(json.loads(manifest.read_text()), kind)
    if kind == 'build-tools':
        # Compression libraries belong to adb/f2fs targets, not build-tools.
        records = [record for record in records if record['path'] not in ('src/lz4', 'src/zstd')]
    if api <= 28:
        records.append({'path': 'src/safe-iop',
                        'url': 'https://android.googlesource.com/platform/external/safe-iop'})
    android_tag = ANDROID.fullmatch(tag)
    if android_tag and int(android_tag[1]) < 11:
        # Incremental delivery entered the AOSP tree in Android 11. Older
        # manifests have no project tag and the native tools don't use it.
        records = [record for record in records if record['path'] != 'src/incremental_delivery']
    if tag.startswith('android-') and int(tag.split('-')[1].split('.')[0]) >= 17:
        records.append({'path': 'src/fs_mgr', 'url': 'https://android.googlesource.com/platform/system/fs/fs_mgr'})
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        projects = dict(pool.map(project, records))
    # Before Android split these repositories, their sources lived under
    # system/core. Use that same selected AOSP commit and record the exact path.
    for target, record in projects.items():
        if not record.get('alias'):
            continue
        origin, subdir = record['alias']
        source = port / origin / subdir
        require(source.is_dir(), f'{target}: no split project tag or monolithic source {origin}/{subdir}')
        destination = port / target
        if destination.exists():
            # No checkout was fetched for an alias. Refuse a nonempty path
            # rather than replacing a previous source tree.
            if destination.is_symlink():
                destination.unlink()
            elif destination.is_dir():
                for child in destination.iterdir():
                    if child.is_symlink():
                        child.unlink()
                destination.rmdir()
            else:
                destination.unlink()
        if target in ('src/logging', 'src/unwinding'):
            destination.mkdir()
            destination /= subdir
        destination.symlink_to(source, target_is_directory=True)
        projects[target] = {'url': projects[origin]['url'], 'commit': projects[origin]['commit'],
                            'tag': projects[origin]['tag'], 'path': origin + '/' + subdir}
    if kind == 'platform-tools':
        # Older platform-tools manifests may resolve mkbootimg through the
        # monolithic system/core tree, which no longer contains bootimg.h.
        # Fastboot needs the standalone AOSP project with its public header.
        header = port / 'src/mkbootimg/include/bootimg/bootimg.h'
        # Android 8.1 and older still keep bootimg.h in system/core itself.
        if not header.is_file() and not (port / 'src/mkbootimg/bootimg.h').is_file():
            url = 'https://android.googlesource.com/platform/system/tools/mkbootimg'
            refs = subprocess.check_output(['git', 'ls-remote', '--tags', '--refs', url],
                                            text=True)
            available = {line.split('refs/tags/', 1)[1] for line in refs.splitlines()
                         if 'refs/tags/' in line}
            selected = nearest_project_tag(tag, available, levels)
            require(selected in available, f'mkbootimg: no source tag compatible with {tag}')
            destination = port / 'src/mkbootimg'
            if destination.is_symlink():
                destination.unlink()
            commit = fetch(url, destination, 'refs/tags/' + selected)
            require(header.is_file(), f'mkbootimg {selected} has no include/bootimg/bootimg.h')
            projects['src/mkbootimg'] = {'url': url, 'commit': commit, 'tag': selected}
    return projects


def agent(work, src, protoc):
    # Generate adb's embedded FastDeploy helper from the checked-out AOSP sources.
    sdk = Path(os.environ['ANDROID_HOME'])
    jar = sdk / 'platforms/android-35/android.jar'
    d8 = sdk / 'build-tools/35.0.1/d8'
    compiler = subprocess.check_output([protoc, '--version'], text=True).split()[-1]
    revision = {'33.5': '4.33.5', '25.8': '3.25.8'}.get(compiler, '3.21.12')
    lite = work / f'lite-{revision}.jar'
    if not lite.exists():
        artifact = f'com/google/protobuf/protobuf-javalite/{revision}/protobuf-javalite-{revision}.jar'
        try:
            urllib.request.urlretrieve('https://repo.maven.apache.org/maven2/' + artifact, lite)
        except urllib.error.URLError:
            urllib.request.urlretrieve('https://maven-central.storage-download.googleapis.com/maven2/' + artifact, lite)
    require(hashlib.sha256(lite.read_bytes()).hexdigest() == LITE_SHA[revision], 'protobuf-javalite digest')
    files = src / 'adb/fastdeploy'
    gen, classes, dex = [work / name for name in ('gen', 'classes', 'dex')]
    for d in (gen, classes, dex):
        d.mkdir(exist_ok=True)
    run(protoc, f'--java_out=lite:{gen}', '-I', files / 'proto', *sorted(files.glob('proto/*.proto')))
    helper = files / 'deployagent'
    run('javac', '--release', '8', '-cp', f'{jar}:{lite}', '-d', classes,
        *sorted(gen.rglob('*.java')), *sorted((helper / 'src').rglob('*.java')))
    run(d8, '--min-api', '24', '--lib', jar, '--output', dex, *sorted(classes.rglob('*.class')), lite)
    archive = work / 'agent.jar'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr(zipfile.ZipInfo('classes.dex'), (dex / 'classes.dex').read_bytes())
    for name, data in [('Agent', archive), ('AgentScript', helper / 'deployagent.sh')]:
        out = helper / ('deploy' + name.lower() + '.inc')
        out.write_text('unsigned char kDeploy' + name + '[] = {' + ','.join(map(str, data.read_bytes())) + '};\n')


def compat(src):
    # liblog is compiled into these binaries. Its own declarations describe the
    # Android system library's availability, not this static implementation.
    def edit(name, old, new):
        path = src / name
        if path.exists() and old in (text := path.read_text()):
            path.write_text(text.replace(old, new))
    # CombinedIterator returns a pair of references by value. libc++ swaps temporaries.
    edit('base/libs/androidfw/include/androidfw/CombinedIterator.h',
         'swap(RefPair& l, RefPair& r)', 'swap(RefPair l, RefPair r)')
    adapt_android_log_api(src)
    # The port builds these two APEX libraries into the host executable. The
    # system APEX API floor is not the API floor of those local definitions.
    for library in ('pairing_connection', 'pairing_auth'):
        edit(f'adb/{library}/include/adb/pairing/{library}.h', '__INTRODUCED_IN(30)', '')
    adapt_bundled_pairing_api(src)
    edit('libbase/include/android-base/unique_fd.h', '#if defined(__BIONIC__)\n',
         '#if defined(__BIONIC__) && __ANDROID_API__ >= 29\n')
    adapt_cmsg_page_size(src)
    adapt_bundled_liblog_api(src)
    adapt_log_read_unused(src)
    edit('core/libcutils/native_handle.cpp', '#if !defined(__BIONIC__)\n',
         '#if !defined(__BIONIC__) || __ANDROID_API__ < 29\n')
    edit('libziparchive/zip_archive.cc', '#if defined(__BIONIC__)\n',
         '#if defined(__BIONIC__) && __ANDROID_API__ >= 29\n')
    edit('fmtlib/include/fmt/core.h', 'define FMT_CONSTEVAL consteval', 'define FMT_CONSTEVAL constexpr')
    edit('openscreen/platform/api/task_runner.h', 'std::packaged_task<void() noexcept>',
         'std::packaged_task<void()>')
    # Old adb headers used std::function through transitive libc++ includes.
    for header in (src / 'adb').rglob('*.h'):
        text = header.read_text()
        if 'std::function' in text and '#include <functional>' not in text:
            header.write_text('#include <functional>\n' + text)
    for api in (29, 30, 36):
        edit('core/libprocessgroup/cgrouprc/include/android/cgrouprc.h', f'__INTRODUCED_IN({api})', '')
    adapt_cgroup_api(src)
    edit('art/libartbase/base/unix_file/fd_file.cc', '#if defined(__BIONIC__)\n',
         '#if defined(__BIONIC__) && __ANDROID_API__ >= 29\n')
    edit('art/libartbase/base/metrics/metrics.h', 'std::memory_order::memory_order_', 'std::memory_order_')
    edit('art/libartbase/base/stl_util.h', 'typename Filter>\nstatic inline auto Filter(BaseRange&& range, Filter cond)',
         'typename Pred>\nstatic inline auto Filter(BaseRange&& range, Pred cond)')
    edit('art/libartbase/base/stl_util.h',
         'template <typename Iter, typename Filter>\nstatic inline IterationRange<FilterIterator<Iter, Filter>> Filter(\n'
         '    IterationRange<Iter> it, Filter cond)',
         'template <typename Iter, typename Pred>\nstatic inline IterationRange<FilterIterator<Iter, Pred>> Filter(\n'
         '    IterationRange<Iter> it, Pred cond)')
    edit('libziparchive/zip_archive.cc', 'buf.first, ssize_t(buf.second)', 'buf.first, size_t(buf.second)')
    edit('base/libs/androidfw/include/androidfw/LoadedArsc.h', 'vector<const std::pair<OverlayableInfo',
         'vector<std::pair<OverlayableInfo')
    edit('logging/liblog/logd_reader.cpp', 'buf_size < PAGE_SIZE', 'buf_size < getpagesize()')
    edit('incremental_delivery/incfs/include/incfs_inline.h', 'static constexpr auto kDefaultBufferSize =\n'
         '            INCFS_DEFAULT_PAGE_READ_BUFFER_PAGES * PAGE_SIZE', 'const auto kDefaultBufferSize =\n'
         '            INCFS_DEFAULT_PAGE_READ_BUFFER_PAGES * getpagesize()')
    for ext in ('cpp', 'h'):
        edit('base/tools/aapt2/util/Files.' + ext, 'BuildPath(std::vector<const ', 'BuildPath(std::vector<')
    # libc++ requires the nested type to be complete before instantiating vector<Entry>.
    manager = src / 'base/libs/androidfw/AssetManager2.cpp'
    if manager.is_file():
        text = manager.read_text()
        start = text.find('std::unique_ptr<Theme> AssetManager2::NewTheme()')
        entry = text.find('struct Theme::Entry {')
        if 0 <= start < entry:
            end = text.index('\n};', entry) + 3
            manager.write_text(text[:start] + text[entry:end] + '\n\n' + text[start:entry] + text[end:])
    for method in ('construct', 'destroy'):
        edit('art/libartbase/base/hash_set.h', f'allocfn_.{method}(allocfn_.address(',
             f'std::allocator_traits<decltype(allocfn_)>::{method}(allocfn_, std::addressof(')


def art_definitions(port):
    with (port / 'build-tools/dexdump.cmake').open('a') as out:
        out.write('\nadd_compile_definitions(ART_FRAME_SIZE_LIMIT=7400 ART_BASE_ADDRESS=0x70000000\n')
        for abi in ('arm', 'arm64', 'riscv64', 'x86', 'x86_64'):
            out.write(f'    ART_STACK_OVERFLOW_GAP_{abi}=8192\n')
        out.write(')\n')


def adapt_aapt2_flag_remover(src, cmake_file):
    """Add the flag remover implementation selected by this AOSP source tree."""
    link = Path(src) / 'base/tools/aapt2/link'
    old_remover = 'FlagDisabledResourceRemover.cpp'
    new_remover = 'FlagNotEnabledResourceRemover.cpp'
    if (link / new_remover).is_file():
        remover = new_remover
        text = Path(cmake_file).read_text()
        Path(cmake_file).write_text(text.replace(old_remover[:-4], new_remover[:-4]))
    else:
        remover = old_remover
    source = '${SRC}/base/tools/aapt2/link/' + remover
    path = Path(cmake_file)
    text = path.read_text()
    if source not in text:
        anchor = '${SRC}/base/tools/aapt2/link/FeatureFlagsFilter.cpp'
        require(anchor in text, 'aapt2 CMake port has no resource-linker insertion point')
        path.write_text(text.replace(anchor, anchor + '\n    ' + source))
    require((link / remover).is_file() and source in path.read_text(),
            'selected AAPT2 flag remover is not built')
    return remover


def adapt_aapt2_sources(src, cmake_file):
    """Add source files required by the selected AOSP libaapt2 Android.bp."""
    src = Path(src)
    cmake_file = Path(cmake_file)
    bp = (src / 'base/tools/aapt2/Android.bp').read_text(encoding='utf-8')
    block = re.search(r'(?ms)^cc_library_host_static\s*\{\s*name:\s*"libaapt2",(.*?)(?=^\})', bp)
    require(block is not None, 'AOSP aapt2 Android.bp has no libaapt2 source list')
    source_list = re.search(r'(?s)\bsrcs:\s*\[(.*?)\]', block[1])
    require(source_list is not None, 'AOSP libaapt2 has no source list')
    expected = re.findall(r'"([^"\n]+\.(?:cc|cpp))"', source_list[1])
    text = cmake_file.read_text(encoding='utf-8')
    configured = set(re.findall(r'\$\{SRC\}/base/tools/aapt2/([A-Za-z0-9_./+-]+\.(?:cc|cpp))', text))
    missing = [name for name in expected if name not in configured and
               (src / 'base/tools/aapt2' / name).is_file()]
    if missing:
        anchor = '${AAPT2_PROTO_SRC} ${AAPT2_PROTO_HDRS}'
        require(anchor in text, 'aapt2 CMake port has no library source insertion point')
        text = text.replace(anchor, '\n'.join('${SRC}/base/tools/aapt2/' + name for name in missing) +
                            '\n    ' + anchor)
        cmake_file.write_text(text, encoding='utf-8', newline='\n')
    return missing


def adapt_aapt2_locale_case_collision(src):
    """Avoid Locale.h shadowing <locale.h> on case-insensitive workspaces."""
    directory = Path(src) / 'base/tools/aapt2'
    header = directory / 'Locale.h'
    lowercase = directory / 'locale.h'
    renamed = directory / 'AaptLocale.h'
    if not header.is_file() or not lowercase.exists():
        return
    if not renamed.exists():
        header.rename(renamed)
    for path in directory.rglob('*'):
        if path.suffix not in ('.h', '.cc', '.cpp') or not path.is_file():
            continue
        text = path.read_text(encoding='utf-8')
        changed = text.replace('"Locale.h"', '"AaptLocale.h"')
        if changed != text:
            path.write_text(changed, encoding='utf-8', newline='\n')


def adapt_aidl_cmake(port, src):
    """Match the AIDL executable source list and includes to AOSP Android.bp."""
    cmake = Path(port) / 'build-tools/aidl.cmake'
    src = Path(src)
    if not cmake.is_file():
        return
    text = cmake.read_text(encoding='utf-8')
    source = '$' + '{SRC}/aidl/main_java.cpp'
    if (src / 'aidl/main_java.cpp').is_file() and source not in text:
        anchor = '$' + '{SRC}/aidl/aidl.cpp'
        require(anchor in text, 'aidl.cmake has no AIDL source insertion point')
        text = text.replace(anchor, anchor + '\n    ' + source, 1)
    bp_path = src / 'aidl/Android.bp'
    if bp_path.is_file():
        bp = bp_path.read_text(encoding='utf-8')
        module = re.search(r'(?ms)name:\s*"libaidl-common",(.*?)(?=^\})', bp)
        source_list = re.search(r'(?s)\bsrcs:\s*\[(.*?)\]', module[1]) if module else None
        names = re.findall(r'"([^"\n]+\.(?:cc|cpp))"', source_list[1]) if source_list else []
        if (src / 'aidl/main_java.cpp').is_file():
            names.append('main_java.cpp')
        paths = ['$' + '{SRC}/aidl/' + name for name in names
                 if (src / 'aidl' / name).is_file()]
        missing = [path for path in paths if path not in text]
        if missing:
            text += '\ntarget_sources(aidl PRIVATE\n'
            text += ''.join('    ' + path + '\n' for path in missing) + ')\n'
    include = '$' + '{SRC}/aidl'
    anchor = 'target_include_directories(aidl PRIVATE'
    start = text.find(anchor)
    end = text.find(')', start) if start >= 0 else -1
    if start >= 0 and end >= 0 and include not in text[start:end]:
        text = text.replace(anchor, anchor + '\n    ' + include, 1)
    # The CMake port links gmock into aidl, although Android.bp only links it
    # into the test binary. The standalone executable has no gmock symbols.
    if 'target_link_libraries(aidl' in text:
        text = ''.join(line for line in text.splitlines(True) if line.strip() != 'gmock')
    cmake.write_text(text, encoding='utf-8', newline='\n')


def prune_missing_port_sources(port):
    """Drop optional CMake sources absent from the selected AOSP release tag.

    The checked-in standalone build port evolves faster than some Android source
    tags.  Keep using the actual selected AOSP tree and remove only literal
    standalone ``${SRC}`` C/C++ source-list lines absent from that tree; a
    subsequent configure/build still fails if a required target has no usable
    implementation or symbols.
    """
    port = Path(port)
    src = port / 'src'
    source = re.compile(r'^[ \t]*\$\{SRC\}/([A-Za-z0-9_./+-]+\.(?:c|cc|cpp|cxx|s|S|asm|proto))[ \t]*$', re.M)
    removed = []
    definitions = [port / 'CMakeLists.txt']
    for directory in ('lib', 'build-tools', 'platform-tools'):
        definitions.extend((port / directory).glob('*.cmake'))
        definitions.extend((port / directory).glob('CMakeLists.txt'))
    for cmake in sorted(definitions):
        if not cmake.is_file():
            continue
        text = cmake.read_text(encoding='utf-8')

        def keep(match):
            relative = match.group(1)
            if (src / relative).is_file():
                return match.group(0)
            removed.append((cmake.relative_to(port).as_posix(), relative))
            return ''

        updated = source.sub(keep, text)
        if updated != text:
            cmake.write_text(updated, encoding='utf-8', newline='\n')
    return removed


def adapt_dependency_layout(port, include_compression=True):
    """Use build definitions present in the selected tree, never newer sources."""
    port = Path(port)
    src = port / 'src'
    root = port / 'CMakeLists.txt'
    text = root.read_text()
    layouts = {'pcre': ('pcre/dist2',)}
    if include_compression:
        layouts['lz4/build/cmake'] = ('lz4/contrib/cmake_unofficial',)
        # lz4 r126's CMake project has no static library target.
        if (src / 'lz4/cmake_unofficial/CMakeLists.txt').is_file():
            del layouts['lz4/build/cmake']
            text = text.replace('add_subdirectory(src/lz4/build/cmake EXCLUDE_FROM_ALL)',
                                'file(GLOB AIDE_LZ4_SOURCES ${SRC}/lz4/lib/*.c)\n'
                                'add_library(lz4_static STATIC ${AIDE_LZ4_SOURCES})\n'
                                'target_include_directories(lz4_static PUBLIC ${SRC}/lz4/lib)')
    for project, alternatives in layouts.items():
        if not (src / project / 'CMakeLists.txt').is_file():
            replacement = next((p for p in alternatives if (src / p / 'CMakeLists.txt').is_file()), None)
            require(replacement is not None, f'no CMake entry point in selected source {project}')
            text = text.replace(f'add_subdirectory(src/{project} EXCLUDE_FROM_ALL)',
                                f'add_subdirectory(src/{replacement} EXCLUDE_FROM_ALL)')
    if not (src / 'zstd/build/cmake/CMakeLists.txt').is_file():
        text = text.replace('add_subdirectory(src/zstd/build/cmake EXCLUDE_FROM_ALL)\n', '')
    # AOSP's older zopfli tree only supplies Android.bp/Android.mk. The library
    # consists of the C units in src/zopfli except the command-line frontend.
    if not (src / 'zopfli/CMakeLists.txt').is_file():
        library = ('file(GLOB AIDE_ZOPFLI_SOURCES ${SRC}/zopfli/src/zopfli/*.c)\n'
                   'list(FILTER AIDE_ZOPFLI_SOURCES EXCLUDE REGEX "zopfli_bin[.]c$")\n'
                   'add_library(libzopfli STATIC ${AIDE_ZOPFLI_SOURCES})\n'
                   'target_include_directories(libzopfli PUBLIC ${SRC}/zopfli/src)')
        require((src / 'zopfli/src/zopfli/zopfli_lib.c').is_file(), 'missing selected zopfli sources')
        text = text.replace('add_subdirectory(src/zopfli EXCLUDE_FROM_ALL)', library)
    root.write_text(text)


def prune_build_tools_optional_libraries(port):
    """Drop compression links that build-tools do not fetch, keeping libincfs."""
    for target in ('aapt.cmake', 'aapt2.cmake', 'split-select.cmake'):
        path = Path(port) / 'build-tools' / target
        lines = path.read_text().splitlines(True)
        path.write_text(''.join(line for line in lines
                                if not line.strip().endswith(('lz4_static', 'libzstd_static'))))


def omit_optional_project(port, project):
    """Remove one unused port project and its target references when absent."""
    port = Path(port)
    root = port / 'CMakeLists.txt'
    root.write_text(''.join(line for line in root.read_text().splitlines(True)
                            if f'add_subdirectory(src/{project} ' not in line))
    lib_cmake = port / 'lib/CMakeLists.txt'
    include_name = {'openscreen': 'libopenscreen.cmake', 'mdnsresponder': 'libmdnssd.cmake',
                    'libusb': 'libusb.cmake', 'incremental_delivery': 'libincfs.cmake'}.get(project)
    targets = {'openscreen': {'libopenscreen'}, 'mdnsresponder': {'libmdnssd'},
                'libusb': {'libusb'}, 'fmtlib': {'fmt::fmt'},
                'abseil-cpp': {'absl::base', 'absl::strings'},
                'incremental_delivery': {'libincfs'}, 'brotli': {
                    'brotlicommon', 'brotlidec', 'brotlienc', 'brotlicommon-static',
                    'brotlidec-static', 'brotlienc-static'}, 'googletest': {'gtest', 'gmock'}}
    target_names = targets.get(project, set())
    if include_name or target_names:
        lib_cmake.write_text(''.join(line for line in lib_cmake.read_text().splitlines(True)
                                     if not include_name or f'include({include_name})' not in line))
    if target_names:
        definitions = [cmake for directory in ('lib', 'build-tools', 'platform-tools')
                       for cmake in (port / directory).glob('*.cmake')]
        for cmake in definitions:
            text = ''.join(line for line in cmake.read_text().splitlines(True)
                           if line.strip() not in target_names and
                           not (project == 'brotli' and line.strip() == '${SRC}/brotli/c/include') and
                           not (project == 'fmtlib' and line.strip() == '${SRC}/fmtlib/include') and
                           not (project == 'incremental_delivery' and
                                line.strip().startswith('${SRC}/incremental_delivery/')))
            for target in target_names:
                text = re.sub(rf'(?<![A-Za-z0-9_:.+-]){re.escape(target)}(?=[ \t)]|$)', '', text)
            text = re.sub(r'(?m)^target_link_libraries\([^\s]+\s+(?:PUBLIC|PRIVATE|INTERFACE)\s*\)\s*$', '', text)
            cmake.write_text(text)


def omit_cmake_target(port, target):
    """Remove a CMake library and references to it from the selected port."""
    port = Path(port)
    definitions = [cmake for directory in ('lib', 'build-tools', 'platform-tools')
                   for cmake in (port / directory).glob('*.cmake')]
    for cmake in definitions:
        lines = cmake.read_text(encoding='utf-8').splitlines(True)
        kept = []
        removing_call = False
        for line in lines:
            if not removing_call and re.match(
                    rf'^[ \t]*(?:add_library|add_executable|target_[a-z_]+)\({re.escape(target)}(?:[ \t)]|$)', line):
                removing_call = not re.search(r'\)[ \t]*(?:#.*)?$', line)
                continue
            if removing_call:
                if re.match(r'^[ \t]*\)[ \t]*(?:#.*)?$', line):
                    removing_call = False
                continue
            if line.strip() != target:
                kept.append(line)
        cmake.write_text(''.join(kept), encoding='utf-8', newline='\n')


def adapt_legacy_adb(port):
    """Make the modern ADB port match the Android 10 host library layout."""
    port = Path(port)
    for target in ('libadb_crypto', 'libadb_tls_connection', 'libadb_pairing_connection',
                   'libadb_pairing_auth', 'libadb_sysdeps'):
        omit_cmake_target(port, target)
    # Android 10's libcrypto_utils implementation is C, not C++.
    source = '${SRC}/core/libcrypto_utils/android_pubkey.cpp'
    replacement = '${SRC}/core/libcrypto_utils/android_pubkey.c'
    for cmake in (port / 'platform-tools').glob('*.cmake'):
        text = cmake.read_text()
        if source in text:
            cmake.write_text(text.replace(source, replacement))
    # Android 10 fastboot passes unique_fd to the int-based ZIP/POSIX APIs.
    # Its Android.bp does not opt out of that implicit conversion.
    adapt_fastboot_fd_compat(port)
    adb = port / 'platform-tools/adb.cmake'
    if adb.is_file():
        text = adb.read_text()
        for target in ('libadb', 'libfastdeploy', 'adb'):
            include = f'target_include_directories({target} PRIVATE ${{SRC}}/core/libutils/include)\n'
            if include not in text:
                text += include
        for relative in ('transport_local.cpp', 'transport_usb.cpp'):
            unit = '${SRC}/adb/' + relative
            if (port / 'src/adb' / relative).is_file() and unit not in text:
                text += f'target_sources(libadb PRIVATE {unit})\n'
        definition = 'target_compile_definitions(libfastdeploy PRIVATE ADB_HOST=1)\n'
        if definition not in text:
            text += definition
        adb.write_text(text, encoding='utf-8', newline='\n')
    adapt_adb_usb_dispatch(port)
def adapt_fastboot_fd_compat(port):
    """Keep the old fastboot int-based file APIs compatible with unique_fd."""
    path = Path(port) / 'platform-tools/fastboot.cmake'
    if path.is_file():
        text = path.read_text(encoding='utf-8')
        text = text.replace('    -DANDROID_BASE_UNIQUE_FD_DISABLE_IMPLICIT_CONVERSION\n', '')
        path.write_text(text, encoding='utf-8', newline='\n')


def adapt_adb_usb_dispatch(port):
    """Compile ADB's USB lifecycle dispatcher when present in the selected AOSP tag."""
    port = Path(port)
    cmake = port / 'platform-tools/adb.cmake'
    source = port / 'src/adb/client/usb_dispatch.cpp'
    unit = '${SRC}/adb/client/usb_dispatch.cpp'
    if not cmake.is_file() or not source.is_file():
        return False
    text = cmake.read_text(encoding='utf-8')
    if unit in text:
        return False
    cmake.write_text(text + f'\ntarget_sources(libadb PRIVATE {unit})\n',
                     encoding='utf-8', newline='\n')
    return True


def adapt_legacy_boringssl(port, src):
    """Demote warnings promoted by modern Clang in Android 10 BoringSSL."""
    port, src = Path(port), Path(src)
    boring = src / 'boringssl'
    if not (boring / 'CMakeLists.txt').exists():
        boring /= 'src'
    rules = (
        (boring / 'CMakeLists.txt',
        '\nforeach(t crypto ssl x509 fipsmodule)\nif(TARGET ${t})\n'
         'target_compile_options(${t} PRIVATE -Wno-error -Wno-error=array-parameter '
         '-Wno-error=unused-but-set-variable)\nendif()\nendforeach()\n'),
        (port / 'CMakeLists.txt',
        '\nforeach(t crypto ssl x509 fipsmodule)\nif(TARGET ${t})\n'
         'target_compile_options(${t} PRIVATE -Wno-error=array-parameter)\n'
         'endif()\nendforeach()\n'),
    )
    for path, rule in rules:
        text = path.read_text()
        old = 'foreach(t crypto ssl fipsmodule)'
        new = 'foreach(t crypto ssl x509 fipsmodule)'
        if old in text:
            path.write_text(text.replace(old, new))
        elif new not in text:
            path.write_text(text + rule)
    # Android 9 and older split crypto into one object library per directory,
    # which the target list above does not cover. Don't promote their warnings.
    cmake = boring / 'CMakeLists.txt'
    cmake.write_text(cmake.read_text().replace('set(C_CXX_FLAGS "-Werror ', 'set(C_CXX_FLAGS "'))
    header = boring / 'crypto/fipsmodule/bn/internal.h'
    implementation = boring / 'crypto/fipsmodule/bn/generic.c'
    if header.is_file() and implementation.is_file():
        declaration = 'void bn_sqr_comba8(BN_ULONG r[16], const BN_ULONG a[4]);'
        definition = 'void bn_sqr_comba8(BN_ULONG r[16], const BN_ULONG a[8])'
        if definition in implementation.read_text(encoding='utf-8'):
            text = header.read_text(encoding='utf-8')
            header.write_text(text.replace(declaration, definition + ';'),
                              encoding='utf-8', newline='\n')
    selinux = port / 'lib/libselinux.cmake'
    if selinux.is_file():
        text = selinux.read_text()
        boring_headers = next((rel for rel in ('boringssl/src/include', 'boringssl/include')
                               if (src / rel / 'openssl/sha.h').is_file()), None)
        if boring_headers:
            include = '${SRC}/' + boring_headers
            anchor = '    ${SRC}/selinux/libselinux/include'
            if include not in text and anchor in text:
                selinux.write_text(text.replace(anchor, anchor + chr(10) + '    ' + include, 1))


def adapt_libbase_log_symbols(port):
    """Build the AOSP libbase adapter expected by the selected logging.cpp."""
    port = Path(port)
    source = port / 'src/libbase/liblog_symbols.cpp'
    cmake = port / 'lib/libbase.cmake'
    if source.is_file() and cmake.is_file():
        text = cmake.read_text(encoding='utf-8')
        unit = '${SRC}/libbase/liblog_symbols.cpp'
        if unit not in text:
            anchor = '    ${SRC}/libbase/logging.cpp\n'
            require(anchor in text, 'libbase CMake has no logging.cpp insertion point')
            cmake.write_text(text.replace(anchor, anchor + '    ' + unit + '\n', 1),
                             encoding='utf-8', newline='\n')


def adapt_libutils_static_init(port):
    """Build libutils Static.cpp where the selected tree still initializes strings there.

    Older libutils sets up the shared empty String8/String16 buffers from a static
    constructor in Static.cpp. The CMake port lists only newer sources, and without
    that object the first empty string dereferences a null buffer.
    """
    port = Path(port)
    cmake = port / 'lib/libutils.cmake'
    source = '${SRC}/core/libutils/Static.cpp'
    if not cmake.is_file() or not (port / 'src/core/libutils/Static.cpp').is_file():
        return False
    text = cmake.read_text(encoding='utf-8')
    if source in text:
        return False
    cmake.write_text(text + f'\ntarget_sources(libutils PRIVATE {source})\n',
                     encoding='utf-8', newline='\n')
    return True


def adapt_build_number(port, version):
    """Stamp the package version over Soong's placeholder build number."""
    name = 'src/soong/cc/libbuildversion/libbuildversion.cpp'
    path = Path(port) / name
    if not path.is_file():
        return
    # Android 9 spells the placeholder as a literal; later trees use a macro.
    literal = '"SOONG BUILD NUMBER PLACEHOLDER"'
    initializer = 'soong_build_number[128] = '
    placeholder = literal if initializer + literal in path.read_text() else 'PLACEHOLDER'
    replace_port_rule(port, name, initializer + placeholder, f'{initializer}"{version}"')


def adapt_libusb_poll_posix(port):
    """Build libusb's POSIX pipe helper required by the Linux backends."""
    port = Path(port)
    source = port / 'src/libusb/libusb/os/poll_posix.c'
    cmake = port / 'lib/libusb.cmake'
    if source.is_file() and cmake.is_file():
        text = cmake.read_text(encoding='utf-8')
        unit = '${SRC}/libusb/libusb/os/poll_posix.c'
        if unit not in text:
            anchor = '    ${SRC}/libusb/libusb/os/linux_usbfs.c\n'
            require(anchor in text, 'libusb CMake has no Linux USB source insertion point')
            cmake.write_text(text.replace(anchor, anchor + '    ' + unit + '\n', 1),
                             encoding='utf-8', newline='\n')


def adapt_cmsg_page_size(src):
    """Use runtime page size where old Bionic headers lack page-size constants."""
    src = Path(src)
    for relative in ('libbase/cmsg.cpp', 'logging/liblog/properties.cpp'):
        path = src / relative
        if path.is_file():
            text = path.read_text()
            text = text.replace('#include <sys/user.h>', '#include <unistd.h>')
            text = text.replace('PAGE_SIZE', 'getpagesize()')
            text = text.replace('sysconf(_SC_getpagesize())', 'getpagesize()')
            path.write_text(text, encoding='utf-8', newline='\n')


def adapt_bundled_liblog_api(src):
    """Expose newer liblog declarations for tools linking the bundled implementation."""
    path = Path(src) / 'logging/liblog/include/android/log.h'
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8')
    guard = '#if !defined(__ANDROID__) || __ANDROID_API__ >= 30\n'
    footer = ('void __android_log_set_default_tag(const char* tag) ;\n#endif\n\n'
              '#ifdef __cplusplus')
    if guard not in text or footer not in text:
        return False
    text = text.replace(guard, '', 1).replace(footer,
            'void __android_log_set_default_tag(const char* tag) ;\n\n#ifdef __cplusplus', 1)
    path.write_text(text, encoding='utf-8', newline='\n')
    return True


def adapt_bundled_pairing_api(src):
    """Expose pairing declarations supplied by the bundled local implementation."""
    src = Path(src)
    changed = False
    condition = '#if !defined(__ANDROID__) || __ANDROID_API__ >= 30\n'
    footer = '#endif  //!__ANDROID__ || __ANDROID_API__ >= 30\n__END_DECLS'
    for library in ('pairing_connection', 'pairing_auth'):
        root = src / f'adb/{library}/include'
        for header in root.rglob('*.h'):
            text = header.read_text(encoding='utf-8')
            updated = text.replace(condition, '', 1).replace(footer, '__END_DECLS', 1)
            if updated != text:
                header.write_text(updated, encoding='utf-8', newline='\n')
                changed = True
    return changed


def adapt_log_read_unused(src):
    """Keep Bionic's __unused attribute visible while parsing fortified fcntl."""
    path = Path(src) / 'core/include/log/log_read.h'
    if path.is_file():
        text = path.read_text()
        text = text.replace('#undef __unused\n', '')
        path.write_text(text, encoding='utf-8', newline='\n')


def link_protobuf_abseil(src):
    """Link AOSP protobuf to its checked-out Abseil tree when both exist."""
    src = Path(src)
    proto = src / 'protobuf'
    bundled = proto / 'third_party/abseil-cpp'
    abseil = src / 'abseil-cpp'
    if ((proto / 'third_party/utf8_range').exists() and
            (abseil / 'CMakeLists.txt').is_file() and not bundled.exists()):
        bundled.symlink_to(abseil)
        return True
    return False


def patch_abseil_for_googletest(src):
    """Use the checked-out GoogleTest tree when old Abseil configs require it."""
    path = Path(src) / 'abseil-cpp/CMakeLists.txt'
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8')
    patched = text.replace('/usr/src/googletest', '${CMAKE_SOURCE_DIR}/src/googletest')
    if patched != text:
        path.write_text(patched, encoding='utf-8', newline='\n')
    return True


def patch_legacy_gmock_warnings(cmake, major):
    """Keep old GoogleMock's deprecated-copy warning from becoming an error."""
    if major > 32:
        return False
    path = Path(cmake)
    text = path.read_text(encoding='utf-8')
    marker = 'target_compile_options(gmock PRIVATE -Wno-error=deprecated-copy)'
    if marker in text:
        return False
    path.write_text(text + '\nif(TARGET gmock)\n' + marker + '\nendif()\n',
                    encoding='utf-8', newline='\n')
    return True


def adapt_android_log_api(src):
    """Expose locally built Android 11 liblog declarations at the API 28 floor."""
    path = Path(src) / 'logging/liblog/include/android/log.h'
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8')
    updated = text.replace('#if !defined(__ANDROID__) || __ANDROID_API__ >= 30',
                           '#if !defined(__ANDROID__) || __ANDROID_API__ >= 28')
    updated = updated.replace('__INTRODUCED_IN(30)', '')
    if updated != text:
        path.write_text(updated, encoding='utf-8', newline='\n')
    return True


def adapt_cgroup_api(src):
    """Expose AOSP's locally built cgroup API at the package's API 28 floor."""
    path = Path(src) / 'core/libprocessgroup/cgrouprc/include/android/cgrouprc.h'
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8')
    updated = text.replace('#if __ANDROID_API__ >= __ANDROID_API_Q__', '#if __ANDROID_API__ >= 28')
    updated = updated.replace('#if __ANDROID_API__ >= __ANDROID_API_R__', '#if __ANDROID_API__ >= 28')
    if updated != text:
        path.write_text(updated, encoding='utf-8', newline='\n')
    return True


def adapt_legacy_ziparchive(port, major):
    """Use the ZIP source dialect required by the selected AOSP API line."""
    if major > 32:
        return False
    path = Path(port) / 'lib/libziparchive.cmake'
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8')
    standard = 20 if major >= 31 else 17
    rule = f'set_target_properties(libziparchive PROPERTIES CXX_STANDARD {standard})'
    for previous in (17, 20):
        old_rule = f'set_target_properties(libziparchive PROPERTIES CXX_STANDARD {previous})'
        if old_rule in text:
            if old_rule == rule:
                return False
            path.write_text(text.replace(old_rule, rule, 1), encoding='utf-8', newline='\n')
            return True
    path.write_text(text + '\n' + rule + '\n', encoding='utf-8', newline='\n')
    return True


def adapt_legacy_jsoncpp(port, major):
    """Link old build definitions to the jsoncpp_lib target provided by AOSP."""
    if major > 32:
        return False
    changed = False
    for directory in ('build-tools', 'platform-tools'):
        for path in (Path(port) / directory).glob('*.cmake'):
            text = path.read_text(encoding='utf-8')
            updated = text.replace('jsoncpp_static', 'jsoncpp_lib')
            if updated != text:
                path.write_text(updated, encoding='utf-8', newline='\n')
                changed = True
    root = Path(port) / 'CMakeLists.txt'
    if root.is_file():
        text = root.read_text(encoding='utf-8')
        anchor = 'add_subdirectory(src/jsoncpp EXCLUDE_FROM_ALL)'
        alias = ('if(TARGET jsoncpp_static AND NOT TARGET jsoncpp_lib)\n'
                 '    add_library(jsoncpp_lib ALIAS jsoncpp_static)\n'
                 'endif()')
        if alias not in text and anchor in text:
            root.write_text(text.replace(anchor, anchor + '\n' + alias, 1),
                            encoding='utf-8', newline='\n')
            changed = True
    return changed


def adapt_aidl_generated_headers(port, major):
    """Add the source include path for Android 11+ generated AIDL parser headers."""
    if major > 32:
        return False
    path = Path(port) / 'build-tools/CMakeLists.txt'
    text = path.read_text(encoding='utf-8')
    rule = 'target_include_directories(aidl PRIVATE $' + '{SRC}/aidl)'
    if rule in text:
        return False
    path.write_text(text + '\n' + rule + '\n', encoding='utf-8', newline='\n')
    return True


def adapt_aidl_flex_types(src):
    """Bridge Bison's C++ parser types to the C-style Flex scanner interface."""
    marker = '#define YYSTYPE yy::parser::semantic_type'
    src = Path(src)
    module_header = src / 'aidl/aidl_language_y-module.h'
    if module_header.is_file():
        path = module_header
        include = '#include <aidl_language_y.h>\n'
    else:
        # Android 12's standalone AIDL target compiles the scanner generated
        # from this source directly, without Soong's module-header wrapper.
        path = src / 'aidl/aidl_language_l.ll'
        include = '#include \"aidl_language_y.h\"\n'
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8')
    if marker in text:
        return False
    if include not in text:
        return False
    text = text.replace(include, include
                        + '#define YYSTYPE yy::parser::semantic_type\n'
                        + '#define YYLTYPE yy::parser::location_type\n', 1)
    path.write_text(text, encoding='utf-8', newline='\n')
    return True


def adapt_aidl_sources(port):
    """Match the AIDL target's C++ units and static libraries to AOSP."""
    port = Path(port)
    bp = port / 'src/aidl/Android.bp'
    if not bp.is_file():
        return []
    text = bp.read_text(encoding='utf-8')
    block = re.search(r'(?s)name:\s*"libaidl-common"(.*?)(?=\n\})', text)
    if not block:
        return []
    source_list = re.search(r'(?s)srcs:\s*\[(.*?)\]', block[1])
    if not source_list:
        return []
    expected = re.findall(r'"([^"\n]+\.cpp)"', source_list[1])
    cmake = port / 'build-tools/aidl.cmake'
    configured = cmake.read_text(encoding='utf-8')
    missing = [name for name in expected if ('/' + name) not in configured and
               (port / 'src/aidl' / name).is_file()]
    if missing:
        cmake.write_text(configured + '\ntarget_sources(aidl PRIVATE\n' +
                         ''.join('    $' + '{SRC}/aidl/' + name + '\n' for name in missing) + ')\n',
                         encoding='utf-8', newline='\n')
    defaults = re.search(r'(?ms)cc_defaults\s*\{\s*name:\s*"aidl_defaults",(.*?)^\}', text)
    libraries = re.search(r'(?s)static_libs:\s*\[(.*?)\]', defaults[1]) if defaults else None
    configured = cmake.read_text(encoding='utf-8')
    if (libraries and '"libgtest"' in libraries[1] and
            not re.search(r'(?s)target_link_libraries\s*\(\s*aidl\b[^)]*\bgtest\b', configured)):
        with cmake.open('a', encoding='utf-8', newline='\n') as out:
            out.write('\ntarget_link_libraries(aidl gtest)\n')
    return missing


def adapt_expat_static_link(src, major):
    """Build the older Expat port statically instead of shipping libexpat.so."""
    if major > 34:
        return False
    path = Path(src) / 'expat/CMakeLists.txt'
    if not path.is_file():
        return False
    text = path.read_text(encoding='utf-8')
    # Android 9's Expat 2.2 calls the same option BUILD_shared.
    for name in ('EXPAT_SHARED_LIBS', 'BUILD_shared'):
        old = f'option({name} "build a shared expat library" ON)'
        new = f'option({name} "build a shared expat library" OFF)'
        if old in text:
            path.write_text(text.replace(old, new, 1), encoding='utf-8', newline='\n')
            return True
    return False


def needs_dex_file_stream_patch(src):
    """Avoid adding a port fallback when the selected ART tag already defines it."""
    path = Path(src) / 'art/libdexfile/dex/dex_file.cc'
    if not path.is_file():
        return True
    text = path.read_text(encoding='utf-8')
    signature = re.compile(
        r'operator<<\s*\(\s*std::ostream&\s*\w+\s*,\s*'
        r'(?:const\s+)?EncodedArrayValueIterator::ValueType(?:\s*&)?\s+\w+\s*\)')
    return not signature.search(text)


def adapt_dex_file_stream_patch(patch, src):
    """Match the port patch's ValueType parameter to the selected ART header."""
    path = Path(patch)
    text = path.read_text(encoding='utf-8')
    old = ('std::ostream& operator<<(std::ostream& os, '
           'EncodedArrayValueIterator::ValueType rhs) {')
    new = ('std::ostream& operator<<(std::ostream& os, const '
           'EncodedArrayValueIterator::ValueType& rhs) {')
    header = Path(src) / 'art/libdexfile/dex/dex_file.h'
    declaration = header.read_text(encoding='utf-8') if header.is_file() else ''
    uses_const_reference = re.search(
        r'operator<<\s*\(\s*std::ostream&\s*\w+\s*,\s*const\s+'
        r'EncodedArrayValueIterator::ValueType\s*&', declaration)
    updated = text.replace(old, new if uses_const_reference else old)
    if updated != text:
        path.write_text(updated, encoding='utf-8', newline='\n')
    return updated != text


def adapt_host_protobuf(proto):
    """Patch older host protoc source/CMake gaps from the selected AOSP tree."""
    proto = Path(proto)
    comparator = proto / 'src/google/protobuf/compiler/java/java_file.cc'
    if comparator.is_file():
        text = comparator.read_text(encoding='utf-8')
        text = text.replace('bool operator ()(const FieldDescriptor* f1, const FieldDescriptor* f2) {',
                            'bool operator ()(const FieldDescriptor* f1, const FieldDescriptor* f2) const {')
        comparator.write_text(text, encoding='utf-8', newline='\n')
    main = proto / 'src/google/protobuf/compiler/main.cc'
    generator = proto / 'src/google/protobuf/compiler/javamicro/javamicro_generator.cc'
    cmake = proto / 'cmake/libprotoc.cmake'
    if not (main.is_file() and generator.is_file() and cmake.is_file()):
        return
    main_text = main.read_text(encoding='utf-8')
    if 'javamicro_generator.h' not in main_text:
        return
    text = cmake.read_text(encoding='utf-8')
    if 'compiler/javamicro/' in text:
        return
    anchor = 'add_library(libprotoc'
    require(anchor in text, 'protobuf CMake has no libprotoc target for javamicro sources')
    injection = ('file(GLOB aide_javamicro_sources '
                 '${CMAKE_CURRENT_LIST_DIR}/../src/google/protobuf/compiler/javamicro/*.cc)\n'
                 'list(APPEND libprotoc_files ${aide_javamicro_sources})\n')
    cmake.write_text(text.replace(anchor, injection + anchor, 1), encoding='utf-8', newline='\n')


def adapt_port(port, kind, version, omitted_projects=()):
    """Select the Android.bp source layout independently of the CMake port tag."""
    src = port / 'src'
    major = int(version.split('.')[0])
    for project in omitted_projects:
        omit_optional_project(port, project)

    def replace(name, old, new):
        replace_port_rule(port, name, old, new)

    def omit(name, *names):
        path = port / name
        lines = path.read_text().splitlines(True)
        path.write_text(''.join(line for line in lines if not line.strip().endswith(names)))

    # Don't configure unrelated executables: they can require other projects.
    other = 'platform-tools' if kind == 'build-tools' else 'build-tools'
    omit('CMakeLists.txt', 'add_subdirectory(others)', f'add_subdirectory({other})')
    if kind == 'build-tools':
        for dependency in ('lz4', 'zstd'):
            line = f'add_subdirectory(src/{dependency}/build/cmake EXCLUDE_FROM_ALL)'
            root_cmake = (port / 'CMakeLists.txt').read_text()
            if line in root_cmake:
                replace('CMakeLists.txt', line, '')
        prune_build_tools_optional_libraries(port)
    if kind == 'platform-tools' and major < 30:
        # The Android 10 host adb target predates pairing/TLS split libraries
        # added to the modern CMake port. Its source implementation lives in
        # core/adb and core/libcrypto_utils instead.
        adapt_legacy_adb(port)
    adapt_legacy_ziparchive(port, major)
    adapt_legacy_jsoncpp(port, major)
    if kind == 'platform-tools' and 30 <= major <= 32:
        adapt_adb_usb_dispatch(port)
        adapt_fastboot_fd_compat(port)
    adapt_libbase_log_symbols(port)
    adapt_libutils_static_init(port)
    adapt_libusb_poll_posix(port)
    if not (src / 'zstd').exists():
        for target in ('platform-tools/adb.cmake', 'platform-tools/fastboot.cmake',
                       'platform-tools/f2fs-tools.cmake', 'platform-tools/e2fsprogs.cmake'):
            omit(target, 'libzstd_static')
    if not (src / 'incremental_delivery').exists():
        omit('lib/CMakeLists.txt', 'include(libincfs.cmake)')
        omit('platform-tools/adb.cmake', 'libincfs')
        omit('build-tools/aapt.cmake', 'libincfs')
        omit('build-tools/aapt2.cmake', 'libincfs')
        omit('build-tools/split-select.cmake', 'libincfs')
        omit('lib/libandroidfw.cmake', '/incfs_inline')
        omit('build-tools/aapt.cmake', '/incfs')
        omit('build-tools/aapt2.cmake', '/incfs')
    if kind == 'platform-tools' and major <= 28:
        from .legacy_platform import adapt_pcre1
        adapt_pcre1(port)
    adapt_dependency_layout(port, include_compression=kind != 'build-tools')
    if kind == 'build-tools':
        adapt_expat_static_link(src, major)
        from .legacy_port import adapt_png_neon
        adapt_png_neon(port)
        adapt_aidl_cmake(port, src)
    if major <= 33 and kind == 'build-tools':
        # ART predates C++20, while incfs uses C++20. Keep the dialect scoped
        # to the four ART targets rather than changing unrelated libraries.
        with (port / 'build-tools/dexdump.cmake').open('a') as out:
            out.write('\nset_target_properties(libartbase libdexfile libartpalette dexdump '
                      'PROPERTIES CXX_STANDARD 17)\n')
    if major <= 32 and kind == 'build-tools':
        adapt_aidl_generated_headers(port, major)
        adapt_aidl_flex_types(src)
        adapt_aidl_sources(port)
    if major <= 32:
        adapt_legacy_boringssl(port, src)
    root_cmake = (port / 'CMakeLists.txt').read_text()
    for project, source, target in (
            ('boringssl', 'src/boringssl EXCLUDE', 'src/boringssl/src EXCLUDE'),
            ('protobuf', 'src/protobuf EXCLUDE', 'src/protobuf/cmake EXCLUDE'),
            ('expat', 'src/expat/expat EXCLUDE', 'src/expat EXCLUDE')):
        cmake_file = {'boringssl': 'CMakeLists.txt', 'protobuf': 'CMakeLists.txt',
                      'expat': 'expat/CMakeLists.txt'}[project]
        if not (src / project / cmake_file).exists():
            if source in root_cmake:
                replace('CMakeLists.txt', source, target)
                root_cmake = (port / 'CMakeLists.txt').read_text()
            else:
                require(target in root_cmake, f'CMakeLists.txt: missing source layout for {project}')
    if 'googletest' not in omitted_projects:
        replace('CMakeLists.txt', 'add_subdirectory(src/googletest EXCLUDE_FROM_ALL)',
                'if(NOT TARGET gtest)\n    add_subdirectory(src/googletest EXCLUDE_FROM_ALL)\nendif()')
        # Old GoogleMock enables -Werror itself. Clang 21 diagnoses its
        # implicit copy constructor; scope the compatibility flag to gmock.
        patch_legacy_gmock_warnings(port / 'CMakeLists.txt', major)
    if major >= 36:
        replace('build-tools/aapt2.cmake', 'set(INCLUDES',
                'set(INCLUDES\n    ${SRC}/abseil-cpp\n    ${SRC}/protobuf/third_party/utf8_range')
        replace('CMakeLists.txt', 'add_subdirectory(lib)',
                'target_compile_definitions(expat PRIVATE XML_DEV_URANDOM)\nadd_subdirectory(lib)')
        if not (src / 'libbase/abi_compatibility.cpp').exists():
            omit('lib/libbase.cmake', '/abi_compatibility.cpp')
        # e2fsprogs 1.47 adds orphan-file and tar population entry points;
        # the older port list predates these objects.
        e2 = port / 'platform-tools/e2fsprogs.cmake'
        text = e2.read_text()
        text = text.replace('    ${SRC}/e2fsprogs/lib/ext2fs/sha256.c\n',
                            '    ${SRC}/e2fsprogs/lib/ext2fs/sha256.c\n'
                            '    ${SRC}/e2fsprogs/lib/ext2fs/orphan.c\n'
                            '    ${SRC}/e2fsprogs/lib/ext2fs/getenv.c\n')
        text = text.replace('    ${SRC}/e2fsprogs/misc/create_inode.c\n',
                            '    ${SRC}/e2fsprogs/misc/create_inode.c\n'
                            '    ${SRC}/e2fsprogs/misc/create_inode_libarchive.c\n')
        e2.write_text(text)
        # Standalone host tools have no Android aconfig service. Use read-only defaults.
        for filename, prefix, flags in (
                  ('base/libs/androidfw/include/android_content_res.h', 'android_content_res',
             ['resource_readwrite_flags', 'xml_file_size_limit', 'bag_readwrite_flags']),
            ('art/libartbase/com_android_art_native_flags.h', 'com_android_art_native_flags', ['test_rw']),
            ('art/libartbase/com_android_art_rw_flags.h', 'com_android_art_rw_flags',
             ['test_rw_flag', 'read_only_dynamic_code_load_ww_log', 'read_only_dynamic_code_load_throw_exception'])):
            path = src / filename
            if not path.exists():
                path.write_text('#pragma once\n' + ''.join(
                    f'inline bool {prefix}_{flag}() {{ return false; }}\n' for flag in flags))
    if major >= 35:
        # Android 15 added the flag-disabled resource remover after the pinned
        # CMake port's source list was written. Android 16 renamed the source
        # and class. Select the implementation present in the checked-out AOSP
        # tree and make sure the port actually compiles it.
        adapt_aapt2_flag_remover(src, port / 'build-tools/aapt2.cmake')
    if 'aapt2' in TOOLS[kind] and (src / 'base/tools/aapt2/Android.bp').is_file():
        adapt_aapt2_locale_case_collision(src)
        added = adapt_aapt2_sources(src, port / 'build-tools/aapt2.cmake')
        if added:
            print('Added AOSP aapt2 library sources absent from CMake port:', ', '.join(added), flush=True)
    adapt_legacy_android_mk_projects(src)
    if major >= 36:
        replace('platform-tools/adb.cmake', 'target_include_directories(adb PRIVATE',
                'target_include_directories(adb PRIVATE\n    ${SRC}/brotli/c/include')
        replace('platform-tools/adb.cmake', 'brotlicommon-static', 'brotlicommon')
        replace('platform-tools/adb.cmake', 'brotlidec-static', 'brotlidec')
        replace('platform-tools/adb.cmake', 'brotlienc-static', 'brotlienc')
        replace('platform-tools/adb.cmake', 'openscreen/mdns_service_info.cpp', 'openscreen/mdns_service.cpp')
        replace('platform-tools/adb.cmake', 'client/mdnsresponder_client.cpp',
                'client/mdns_tracker.cpp\n    ${SRC}/adb/client/discovered_services.cpp')
        if major >= 37:
            replace('platform-tools/adb.cmake',
                    '    ${SRC}/adb/client/usb_linux.cpp\n',
                    '    ${SRC}/adb/client/usb_linux.cpp\n'
                    '    ${SRC}/adb/client/usb_linux_netlink.cpp\n')
        replace('platform-tools/adb.cmake', '${SRC}/protobuf/src',
                '${SRC}/protobuf/src\n    ${SRC}/abseil-cpp\n    ${SRC}/protobuf/third_party/utf8_range')
        replace('build-tools/dexdump.cmake', 'malloc_arena_pool.cc', 'calloc_arena_pool.cc')
        omit('build-tools/dexdump.cmake', '/compact_dex_file.cc', '/compact_offset_table.cc',
             '/dex_file_layout.cc')
    if major >= 37 and kind == 'platform-tools':
        replace('platform-tools/fastboot.cmake', '${SRC}/core/fs_mgr', '${SRC}/fs_mgr')
        # Android 17 moved these small support units into the fastboot/libcutils
        # build targets.  The older standalone port predates them, so add the
        # exact AOSP sources rather than supplying stubs for the new symbols.
        replace('platform-tools/fastboot.cmake',
                '    ${SRC}/core/fastboot/fastboot.cpp\n',
                '    ${SRC}/core/fastboot/fastboot.cpp\n'
                '    ${SRC}/core/fastboot/h2h_workaround.cpp\n')
        replace('lib/libcutils.cmake',
                '    ${SRC}/core/libcutils/sockets.cpp\n',
                '    ${SRC}/core/libcutils/sockets.cpp\n'
                '    ${SRC}/core/libcutils/sockets_utils.cpp\n')
        # Use AOSP's C++ OpenScreen backend in this NDK-only build.
        replace('src/adb/client/transport_mdns.cpp', '''    if (mdns::should_use_openscreen()) {
        StartOpenScreenDiscovery();
    } else {
        StartAdbMdnsDiscovery();
    }''', '    StartOpenScreenDiscovery();')
        replace('src/adb/client/transport_mdns.cpp', '''    if (mdns::should_use_openscreen()) {
        return "mdns daemon version [Openscreen discovery 0.0.0]";
    }

    return "mdns daemon version [adb discovery 0.0.0]";''',
                '    return "mdns daemon version [Openscreen discovery 0.0.0]";')
    group = src / 'core/libprocessgroup'
    if major <= 35 and (group / 'cgrouprc/a_cgroup_controller.cpp').is_file():
        replace('lib/libprocessgroup.cmake', '/cgrouprc/cgroup_controller.cpp', '/cgrouprc/a_cgroup_controller.cpp')
        replace('lib/libprocessgroup.cmake', '/cgrouprc/cgroup_file.cpp',
                '/cgrouprc/a_cgroup_file.cpp\n    ${SRC}/core/libprocessgroup/util/util.cpp')
    if major <= 34:
        omit('lib/libbase.cmake', '/result.cpp')
        replace('lib/libutils.cmake', '/libutils/binder/', '/libutils/')
        replace('platform-tools/sqlite3.cmake', '/dist/sqlite-default', '/dist')
        omit('lib/libandroidfw.cmake', '/BigBufferStream.cpp', '/FileStream.cpp', '/NinePatch.cpp',
             '/Png.cpp', '/PngChunkFilter.cpp', '/PngCrunch.cpp', '/PathUtils.cpp')
        for unit in ('ApkParsing', 'BigBuffer', 'ResourceTimer', 'StringPool'):
            if not (src / f'base/libs/androidfw/{unit}.cpp').exists():
                omit('lib/libandroidfw.cmake', f'/{unit}.cpp')
        omit('build-tools/aapt.cmake', '/Utils.cpp')
        omit('build-tools/aidl.cmake', '/aidl_to_common.cpp')
        omit('build-tools/dexdump.cmake', '/pointer_size.cc')
        # PNG and streaming sources moved from aapt2 to androidfw in Android 15.
        extra = ('compile/NinePatch', 'compile/Png', 'compile/PngChunkFilter', 'compile/PngCrunch',
                 'io/BigBufferStream', 'io/FileStream')
        flag_filter = '${SRC}/base/tools/aapt2/link/FeatureFlagsFilter.cpp'
        if flag_filter in (port / 'build-tools/aapt2.cmake').read_text():
            replace('build-tools/aapt2.cmake', flag_filter,
                    '\n    '.join('${SRC}/base/tools/aapt2/' + item + '.cpp' for item in extra))
        replace('build-tools/aapt2.cmake', 'process/ProductFilter.cpp', 'link/ProductFilter.cpp')
    if kind == 'build-tools':
        # The APEX adapter dlopens a private platform library. Link ART's
        # standalone palette implementation for the offline DEX reader.
        omit('build-tools/dexdump.cmake', '/apex/palette.cc')
        replace('build-tools/dexdump.cmake', 'set(INCLUDES', 'set(INCLUDES\n    ${SRC}/art/libartpalette/system')
        art_definitions(port)
        with (port / 'build-tools/CMakeLists.txt').open('a') as out:
            out.write(f'\ntarget_compile_definitions(aidl PRIVATE PLATFORM_SDK_VERSION={major})\n')
        adapt_build_number(port, version)
    if kind == 'build-tools' and major <= 29:
        from .legacy_port import adapt_pre30_build_tools
        adapt_pre30_build_tools(port, omit_cmake_target)
    if kind == 'platform-tools' and major <= 28:
        from .legacy_platform import adapt_pre29_platform_tools
        from .legacy_port import adapt_png_neon, adapt_pre30_build_tools
        adapt_png_neon(port)
        adapt_pre29_platform_tools(port, version, omit_cmake_target)
        adapt_pre30_build_tools(port, omit_cmake_target)
    missing = prune_missing_port_sources(port)
    if missing:
        print('Omitted sources absent from selected AOSP tag:', ', '.join(
            f'{file}:{source}' for file, source in missing), flush=True)


def configure(work, kind, version, ndk, jobs, tools, mapping=None):
    port = work / 'port'
    src = port / 'src'
    proto = src / 'protobuf'
    mapping = mapping or {'template': version}
    template_name = 'plat_tools' if kind == 'platform-tools' else 'build_tools'
    template_path = src / 'development/sdk' / (template_name + '_source.prop_template')
    require(template_path.is_file(), f'missing AOSP {template_name} source template')
    source_version = re.search(r'^Pkg.Revision=(.+)$', template_path.read_text(), re.M)[1].strip()
    source_version = source_version.replace('${PLATFORM_SDK_VERSION}', version.split('.')[0])
    require(source_version == mapping['template'],
            f'AOSP template {source_version} != selected mapping {mapping["template"]}')
    host = work / 'host'
    proto_root = proto if (proto / 'CMakeLists.txt').exists() else proto / 'cmake'
    # Android 7's protobuf 2.6 has no CMake project, and its adb and fastboot
    # have no .proto files either.
    protoc = None
    if kind != 'platform-tools' or (proto_root / 'CMakeLists.txt').is_file():
        adapt_host_protobuf(proto)
        # AOSP sometimes checks out Abseil next to protobuf instead of as its
        # submodule. Older trees can omit Abseil entirely; don't create a dangling link.
        link_protobuf_abseil(src)
        host_config = ['cmake', '-G', 'Ninja', '-S', proto_root, '-B', host,
                       '-Dprotobuf_BUILD_TESTS=OFF',
            '-Dprotobuf_INSTALL=OFF', '-Dutf8_range_ENABLE_TESTS=OFF', '-Dutf8_range_ENABLE_INSTALL=OFF',
                       '-DBUILD_TESTING=OFF', '-DABSL_RUN_TESTS=OFF',
                       '-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
                       f'-DCMAKE_CXX_FLAGS=-I{proto}/config -O1']
        abseil = src / 'abseil-cpp'
        if (abseil / 'CMakeLists.txt').is_file():
            host_config.append(f'-DFETCHCONTENT_SOURCE_DIR_ABSL={abseil}')
        run(*host_config)
        run('cmake', '--build', host, '--target', 'protoc', '-j', jobs)
        protoc = host / 'protoc'
    misc = port / 'patches/misc'
    platform = version
    header = misc / 'platform_tools_version.h'
    header.write_text(f'#define PLATFORM_TOOLS_VERSION "{platform}"\n')
    build_version_include = src / 'soong/cc/libbuildversion/include'
    build_version_include.mkdir(parents=True, exist_ok=True)
    shutil.copy(header, build_version_include)
    inc = src / 'incremental_delivery/sysprop/include'
    inc.mkdir(parents=True, exist_ok=True)
    shutil.copy(misc / 'IncrementalProperties.sysprop.h', inc)
    shutil.copy(misc / 'IncrementalProperties.sysprop.cpp', inc.parent)
    # adb gained FastDeploy, and its embedded helper, in Android 10.
    if kind == 'platform-tools' and (src / 'adb/fastdeploy').is_dir():
        agent(work, src, protoc)
    for path in (src / 'base/tools/aapt2').glob('*.proto'):
        path.write_text(path.read_text().replace('frameworks/base/tools/aapt2/', ''))
    patch_abseil_for_googletest(src)
    gtest = src / 'boringssl/src/third_party/googletest'
    if gtest.parent.exists() and not gtest.exists():
        gtest.symlink_to(src / ('googletest/googletest' if not (src / 'boringssl/CMakeLists.txt').exists() else 'googletest'))
    for patch in sorted((port / 'patches').glob('*.patch')):
        if patch.name in ('instruction_set.h.patch', 'mem_map.cc.patch'):
            continue
        if patch.name == 'dex_file.cc.patch' and not needs_dex_file_stream_patch(src):
            continue
        if patch.name == 'dex_file.cc.patch':
            adapt_dex_file_stream_patch(patch, src)
        if patch.name == 'StringPiece.h.patch':
            text = patch.read_text(encoding='utf-8')
            text = text.replace('\ntemplate <typename TChar>\n inline typename BasicStringPiece<TChar>::const_iterator',
                                '\n+template <typename TChar>\n inline typename BasicStringPiece<TChar>::const_iterator')
            patch.write_text(text, encoding='utf-8', newline='\n')
        for cwd in (port, src):
            cmd = ['patch', '-sf', '-p1', '-i', patch]
            if not subprocess.run(cmd + ['--dry-run'], cwd=cwd, stdout=subprocess.DEVNULL).returncode:
                run(*cmd, cwd=cwd)
                break
    compat(src)
    omitted_projects = {project['omittedProject'] for project in mapping.get('projects', {}).values()
                        if project.get('omittedProject')}
    adapt_port(port, kind, version, omitted_projects)
    build = work / 'target'
    (build / 'src/jsoncpp/lib').mkdir(parents=True, exist_ok=True)
    flags = f'-ffile-prefix-map={work}=. -I{proto}/config -I{proto}/android -Wno-error'
    if int(version.split('.')[0]) < 36:
        flags += ' -UHAVE_REALLOCARRAY'
    if int(version.split('.')[0]) <= 33:
        flags += ' -D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION -D_LIBCPP_ENABLE_CXX20_REMOVED_TYPE_TRAITS'
    expat_options = ('-DEXPAT_SHARED_LIBS=OFF',) if kind == 'build-tools' and major <= 34 else ()
    run('cmake', '-G', 'Ninja', '-S', port, '-B', build, '-DCMAKE_BUILD_TYPE=MinSizeRel',
        '-DCMAKE_POLICY_VERSION_MINIMUM=3.5', *([f'-DPROTOC_PATH={protoc}'] if protoc else []), '-DSDK_STATIC=OFF',
        f'-DCMAKE_TOOLCHAIN_FILE={ndk}/build/cmake/android.toolchain.cmake', '-DANDROID_ABI=arm64-v8a',
        '-DCMAKE_ASM_FLAGS=-march=armv8-a+crypto',
        f'-DANDROID_PLATFORM=android-{API}', '-DANDROID_STL=c++_static', '-DBUILD_SHARED_LIBS=OFF',
        '-Dprotobuf_BUILD_TESTS=OFF', '-Dprotobuf_BUILD_SHARED_LIBS=OFF', '-DPNG_TESTS=OFF', '-DAWK=',
        '-Dprotobuf_INSTALL=OFF', '-Dutf8_range_ENABLE_TESTS=OFF', '-Dutf8_range_ENABLE_INSTALL=OFF',
        '-DEXPAT_BUILD_DOCS=OFF', '-DEXPAT_BUILD_TOOLS=OFF', '-DEXPAT_BUILD_TESTS=OFF',
        '-DBUILD_TESTING=OFF', '-DABSL_RUN_TESTS=OFF', *expat_options, '-DPCRE2_BUILD_TESTS=OFF',
        '-DPCRE2_BUILD_PCRE2GREP=OFF', '-DLZ4_BUILD_CLI=OFF', '-DLZ4_BUILD_LEGACY_LZ4C=OFF',
        f'-DCMAKE_C_FLAGS={flags}', f'-DCMAKE_CXX_FLAGS={flags}', '-DCMAKE_EXE_LINKER_FLAGS=-Wl,--build-id=sha1')
    run('cmake', '--build', build, '-j', jobs, '--target', *tools)


if __name__ == '__main__':
    kind, version, directory = sys.argv[1:]
    require(kind in TOOLS and re.fullmatch(r'\d+\.\d+\.\d+', version), 'invalid kind/version')
    work = Path(directory).resolve()
    work.mkdir(parents=True, exist_ok=True)
    major = version_key(version)[0]
    lock = {'kind': kind, 'version': version, 'native': TOOLS[kind], 'excluded': []}
    if kind == 'build-tools':
        require(major >= CONFIG['minBuildTools'], 'outside supported SDK range')
        package = get_official_package(kind, version)
        archive = _fetch(package, 'downloads')
        lock['googleJava'] = package
        lock['native'], lock['excluded'] = _audit_official_native_inventory(archive, version)
    else:
        require(version in platform_versions(repository_packages()), 'unknown stable platform-tools')
    choices = list(candidates(work / 'templates', kind, major))
    if kind == 'platform-tools' and major >= 31:
        # New Android maintenance releases sometimes drop entire dependencies.
        # Only a tag that covers both discovery backends is usable by this port.
        for project in ('mdnsresponder', 'openscreen'):
            url = 'https://android.googlesource.com/platform/external/' + project
            refs = git(work, 'ls-remote', '--tags', '--refs', url)
            available = {line.split('refs/tags/')[-1] for line in refs.splitlines()}
            choices = [c for c in choices if c['tag'] in available]
    mapping = nearest(version, choices)
    print('Selected AOSP:', mapping, flush=True)
    lock.update(mapping)
    pin = CONFIG['ports']['37' if major >= 36 else '35']
    legacy = kind == 'build-tools' and major <= 25
    if legacy:
        from .legacy import legacy_sources, build_legacy
        lock['port'] = 'packager/legacy'
        projects = legacy_sources(work / 'port/src', lock['tag'], major, fetch)
    else:
        lock['port'] = pin
        projects = sources(work, work / 'port', kind, lock['tag'], pin, mapping['api'])
    lock['projects'] = projects
    template = work / 'port/src/development' / TEMPLATES[kind]
    require(projects['src/development']['commit'] == lock['development'] and
            revision(template.read_text(), mapping['api']) == lock['template'], 'AOSP source changed after selection')
    write_json(work / 'commits.json', lock)
    ndk = Path(os.environ['ANDROID_NDK_HOME'])
    jobs = str(min(6, os.cpu_count() or 2))
    if legacy:
        build_legacy(work, lock, ndk, jobs)
    else:
        configure(work, kind, version, ndk, jobs, lock['native'], lock)
