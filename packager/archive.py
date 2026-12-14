"""Reproducible SDK archives and ELF policy checks (standard library only)."""
from pathlib import Path, PurePosixPath
import hashlib, os, stat, tarfile

from . import require

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()

def _info(path, name):
    st = path.lstat(); ti = tarfile.TarInfo(name)
    ti.uid = ti.gid = 0; ti.uname = ti.gname = ''; ti.mtime = 0
    ti.mode = 0o755 if st.st_mode & 0o111 else 0o644
    if path.is_symlink():
        ti.type = tarfile.SYMTYPE; ti.linkname = os.readlink(path); ti.mode = 0o777
    elif path.is_dir(): ti.type = tarfile.DIRTYPE; ti.mode = 0o755
    else: ti.size = st.st_size
    return ti

def create(source, output, root):
    source, output = Path(source), Path(output); root = root.rstrip('/')
    require(root not in ('', '.', '..') and not any(c in root for c in '/\\:'), 'invalid archive root')
    require(source.is_dir() and not output.resolve().is_relative_to(source.resolve()), 'invalid archive layout')
    files = sorted([source] + list(source.rglob('*')), key=lambda p: p.relative_to(source).as_posix() if p != source else '')
    for path in files:
        require(not path.is_symlink() and (path.is_dir() or path.is_file()),
                f'unsupported archive source entry: {path}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, 'w:xz', format=tarfile.PAX_FORMAT, preset=6) as tar:
        for path in files:
            rel = path.relative_to(source).as_posix(); name = root if path == source else root + '/' + rel
            ti = _info(path, name)
            with open(path, 'rb') if path.is_file() else _Null() as data: tar.addfile(ti, data if path.is_file() else None)
    require(output.stat().st_size < 2**31, 'asset too large')
    return {'sha256': sha256(output), 'size': output.stat().st_size, 'archiveRoot': root}

class _Null:
    def __enter__(self): return self
    def __exit__(self, *args): pass

def unpack(path, destination):
    destination = Path(destination); destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, 'r:*') as tar:
        members = tar.getmembers()
        require(len({m.name.split('/')[0] for m in members}) == 1, 'expected a single archive root')
        for m in members:
            name = PurePosixPath(m.name)
            require('\\' not in m.name and ':' not in m.name and
                    not name.is_absolute() and all(part not in ('', '.', '..') for part in name.parts),
                    'archive path traversal')
            require(m.isfile() or m.isdir(), 'archive contains unsupported special file')
        tar.extractall(destination, filter='data')
