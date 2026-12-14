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
import urllib.request
import zipfile

from . import API, CONFIG, TOOLS, require, write_json

PORT = 'https://github.com/lzhiyong/android-sdk-tools.git'
LITE = 'https://repo.maven.apache.org/maven2/com/google/protobuf/protobuf-javalite/3.21.12/protobuf-javalite-3.21.12.jar'
LITE_SHA = 'cf678ab3fbc992f4b4654a86c03557c21904d635202b67688fcb2eca442c2d40'


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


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


def sources(work, port, tag, pin):
    fetch(PORT, port, pin)
    manifest = port / ('repository.json' if (port / 'repository.json').exists() else 'repos.json')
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
        sha = fetch(url, port / path, 'refs/tags/' + ref, sparse)
        return path, {'url': url, 'commit': sha, 'tag': ref}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        projects = dict(pool.map(project, json.loads(manifest.read_text())))
    write_json(work / 'commits.json', {'tag': tag, 'port': pin, 'projects': projects})


def agent(work, src, protoc):
    # Generate adb's embedded FastDeploy helper from the checked-out AOSP sources.
    sdk = Path(os.environ['ANDROID_HOME'])
    jar = sdk / 'platforms/android-35/android.jar'
    d8 = sdk / 'build-tools/35.0.1/d8'
    lite = work / 'lite.jar'
    if not lite.exists():
        urllib.request.urlretrieve(LITE, lite)
    require(hashlib.sha256(lite.read_bytes()).hexdigest() == LITE_SHA, 'protobuf-javalite digest')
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
    edit('logging/liblog/include/android/log.h', '__INTRODUCED_IN(30)', '')
    # The port builds these two APEX libraries into the host executable. The
    # system APEX API floor is not the API floor of those local definitions.
    for library in ('pairing_connection', 'pairing_auth'):
        edit(f'adb/{library}/include/adb/pairing/{library}.h', '__INTRODUCED_IN(30)', '')
    edit('libbase/include/android-base/unique_fd.h', '#if defined(__BIONIC__)\n',
         '#if defined(__BIONIC__) && __ANDROID_API__ >= 29\n')
    edit('core/libcutils/native_handle.cpp', '#if !defined(__BIONIC__)\n',
         '#if !defined(__BIONIC__) || __ANDROID_API__ < 29\n')
    edit('libziparchive/zip_archive.cc', '#if defined(__BIONIC__)\n',
         '#if defined(__BIONIC__) && __ANDROID_API__ >= 29\n')
    edit('fmtlib/include/fmt/core.h', 'define FMT_CONSTEVAL consteval', 'define FMT_CONSTEVAL constexpr')
    edit('openscreen/platform/api/task_runner.h', 'std::packaged_task<void() noexcept>',
         'std::packaged_task<void()>')


def configure(work, kind, version, ndk, jobs):
    port = work / 'port'
    src = port / 'src'
    template = 'plat_tools' if kind == 'platform-tools' else 'build_tools'
    props = (src / 'development/sdk' / (template + '_source.prop_template')).read_text()
    rev = re.search(r'^Pkg.Revision=(.+)$', props, re.M)[1].strip()
    mapping = CONFIG['buildTools' if kind == 'build-tools' else 'platformTools'][version]
    source_version = rev.replace('${PLATFORM_SDK_VERSION}', version.split('.')[0])
    require(source_version == mapping['template'] == version,
            f'AOSP template {source_version} != recorded source mapping {mapping["template"]}')
    (work / 'source.properties').write_text('Pkg.UserSrc=false\nPkg.Revision=' + version + '\n')
    proto = src / 'protobuf'
    host = work / 'host'
    run('cmake', '-G', 'Ninja', '-S', proto, '-B', host, '-Dprotobuf_BUILD_TESTS=OFF',
        '-DCMAKE_POLICY_VERSION_MINIMUM=3.5', f'-DCMAKE_CXX_FLAGS=-I{proto}/config -O1')
    run('cmake', '--build', host, '--target', 'protoc', '-j', jobs)
    protoc = host / 'protoc'
    misc = port / 'patches/misc'
    platform = version if kind == 'platform-tools' else CONFIG['buildTools'][version]['companions'][0].removeprefix('platform-tools-')
    header = misc / 'platform_tools_version.h'
    header.write_text(f'#define PLATFORM_TOOLS_VERSION "{platform}"\n')
    shutil.copy(header, src / 'soong/cc/libbuildversion/include')
    inc = src / 'incremental_delivery/sysprop/include'
    inc.mkdir(parents=True, exist_ok=True)
    shutil.copy(misc / 'IncrementalProperties.sysprop.h', inc)
    shutil.copy(misc / 'IncrementalProperties.sysprop.cpp', inc.parent)
    if kind == 'platform-tools':
        agent(work, src, protoc)
    for path in (src / 'base/tools/aapt2').glob('*.proto'):
        path.write_text(path.read_text().replace('frameworks/base/tools/aapt2/', ''))
    absl = src / 'abseil-cpp/CMakeLists.txt'
    absl.write_text(absl.read_text().replace('/usr/src/googletest', '${CMAKE_SOURCE_DIR}/src/googletest'))
    gtest = src / 'boringssl/src/third_party/googletest'
    if gtest.parent.exists() and not gtest.exists():
        gtest.symlink_to(src / 'googletest')
    for patch in sorted((port / 'patches').glob('*.patch')):
        for cwd in (port, src):
            cmd = ['patch', '-sf', '-p1', '-i', patch]
            if not subprocess.run(cmd + ['--dry-run'], cwd=cwd, stdout=subprocess.DEVNULL).returncode:
                run(*cmd, cwd=cwd)
                break
    compat(src)
    build = work / 'target'
    flags = f'-ffile-prefix-map={work}=. -I{proto}/config -I{proto}/android -Wno-error -UHAVE_REALLOCARRAY'
    run('cmake', '-G', 'Ninja', '-S', port, '-B', build, '-DCMAKE_BUILD_TYPE=MinSizeRel',
        '-DCMAKE_POLICY_VERSION_MINIMUM=3.5', f'-DPROTOC_PATH={protoc}', '-DSDK_STATIC=OFF',
        f'-DCMAKE_TOOLCHAIN_FILE={ndk}/build/cmake/android.toolchain.cmake', '-DANDROID_ABI=arm64-v8a',
        f'-DANDROID_PLATFORM=android-{API}', '-DANDROID_STL=c++_static', '-DBUILD_SHARED_LIBS=OFF',
        '-Dprotobuf_BUILD_TESTS=OFF', '-Dprotobuf_BUILD_SHARED_LIBS=OFF', '-DPNG_TESTS=OFF',
        f'-DCMAKE_C_FLAGS={flags}', f'-DCMAKE_CXX_FLAGS={flags}', '-DCMAKE_EXE_LINKER_FLAGS=-Wl,--build-id=sha1')
    run('cmake', '--build', build, '-j', jobs, '--target', *TOOLS[kind])


if __name__ == '__main__':
    kind, version, directory = sys.argv[1:]
    require(kind in TOOLS and re.fullmatch(r'\d+\.\d+\.\d+', version), 'invalid kind/version')
    mapping = CONFIG['buildTools' if kind == 'build-tools' else 'platformTools'].get(version)
    reason = CONFIG['hold'].get(f'{kind}-{version}')
    require(not reason, reason)
    require(mapping is not None, f'no AOSP source mapping for {kind} {version}')
    work = Path(directory).resolve()
    work.mkdir(parents=True, exist_ok=True)
    tag = mapping['tag']
    pin = CONFIG['ports']['37' if int(version.split('.')[0]) >= 36 else '35']
    sources(work, work / 'port', tag, pin)
    configure(work, kind, version, Path(os.environ['ANDROID_NDK_HOME']), str(min(6, os.cpu_count() or 2)))
