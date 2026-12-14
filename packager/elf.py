"""Reject host binaries and APIs newer than the package minimum Android API."""
import re
import subprocess
from pathlib import Path

from . import require

ALLOWED = {'libc.so', 'libm.so', 'libdl.so', 'liblog.so', 'libz.so', 'libandroid.so'}
SYMBOL = re.compile(r'^\s*\d+:\s+\S+\s+\S+\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(.+?)\s*$')


def _readelf(*args):
    return subprocess.check_output(['readelf', *args], text=True, stderr=subprocess.STDOUT)


def dynamic_symbols(text):
    """Return (strong undefined, globally defined) dynamic symbol names."""
    undefined, defined = set(), set()
    for line in text.splitlines():
        match = SYMBOL.match(line)
        if not match:
            continue
        _, binding, visibility, section, name = match.groups()
        name = name.split('@', 1)[0]
        if section == 'UND' and binding != 'WEAK':
            undefined.add(name)
        elif section != 'UND' and binding in {'GLOBAL', 'WEAK', 'GNU_UNIQUE'} and visibility in {'DEFAULT', 'PROTECTED'}:
            defined.add(name)
    return undefined, defined


def _api_symbols(sysroot, min_api, needed):
    base = Path(sysroot) / 'usr/lib/aarch64-linux-android' / str(min_api)
    exports = set()
    for name in sorted(needed):
        path = base / name
        require(path.is_file(), f'missing Android API {min_api} stub library {path}')
        _, defined = dynamic_symbols(_readelf('--dyn-syms', '--wide', str(path)))
        exports.update(defined)
    return exports


def inspect(path, min_api=28, sysroot=None):
    path = Path(path)
    header = _readelf('-hW', str(path))
    require(re.search(r'Machine:\s+AArch64\b', header) is not None, f'{path}: not AArch64')
    require(re.search(r'Type:\s+DYN\b', header) is not None, f'{path}: not PIE/shared ELF')

    program_headers = _readelf('-lW', str(path))
    interpreter = re.search(r'Requesting program interpreter:\s*([^\]]+)', program_headers)
    if interpreter:
        require(interpreter.group(1).strip() == '/system/bin/linker64', f'{path}: wrong Android interpreter')

    dynamic = _readelf('-dW', str(path))
    if not path.name.endswith('.so'):
        require(interpreter and re.search(r'FLAGS_1.*\bPIE\b', dynamic), f'{path}: missing PIE/interpreter')
    needed = set()
    for line in dynamic.splitlines():
        match = re.search(r'\(NEEDED\).*?\[([^]]+)\]', line)
        if match:
            needed.add(match.group(1))
    require('libc.so' in needed, f'{path}: missing dynamic bionic dependency')
    for name in needed:
        require(name in ALLOWED, f'{path}: forbidden NEEDED {name}')

    if sysroot is not None:
        undefined, _ = dynamic_symbols(_readelf('--dyn-syms', '--wide', str(path)))
        exports = _api_symbols(sysroot, min_api, needed)
        unavailable = sorted(undefined - exports)
        require(not unavailable, f'{path}: symbols unavailable at Android API {min_api}: {unavailable}')
    return {'path': str(path), 'interpreter': interpreter.group(1).strip() if interpreter else None,
            'needed': sorted(needed), 'apiChecked': sysroot is not None}


def check(path, min_api=28, sysroot=None):
    inspect(path, min_api, sysroot)
    return True


def check_tree(root, min_api=28, sysroot=None):
    root = Path(root)
    checked = []
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            with path.open('rb') as source:
                is_elf = source.read(4) == b'\x7fELF'
        except OSError:
            is_elf = False
        if is_elf:
            checked.append(inspect(path, min_api, sysroot))
    require(bool(checked), f'no ELF objects found in {root}')
    return checked
