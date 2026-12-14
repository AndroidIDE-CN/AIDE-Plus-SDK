"""Official repository2-3.xml and AOSP source verification helpers."""
import hashlib
from pathlib import Path
import re
import urllib.request
import xml.etree.ElementTree as ET

from . import require

REPOSITORY_XML = 'https://dl.google.com/android/repository/repository2-3.xml'


def sha1(path):
    digest = hashlib.sha1()
    with open(path, 'rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def download_official(url, destination, expected_sha1, expected_size=0):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={'User-Agent': 'AIDE-Plus-SDK'})
    with urllib.request.urlopen(request) as source, open(destination, 'wb') as output:
        while block := source.read(1024 * 1024):
            output.write(block)
    require(not expected_size or destination.stat().st_size == expected_size, 'official archive size mismatch')
    require(sha1(destination) == expected_sha1, 'official archive SHA-1 mismatch')
    return destination


def aosp_source_properties(text, package):
    values = re.findall(r'^Pkg\.Revision[ \t]*=[ \t]*(.*)$', text, re.M)
    require(len(values) == 1 and values[0].strip() == package, 'AOSP source.properties mismatch')
    return package


def repository_packages(source=None):
    """Return stable packages and their Linux complete-archive metadata."""
    if source is None:
        with urllib.request.urlopen(REPOSITORY_XML) as response:
            root = ET.fromstring(response.read())
    elif isinstance(source, Path):
        root = ET.parse(source).getroot()
    elif isinstance(source, str) and '<' in source:
        root = ET.fromstring(source)
    elif isinstance(source, str):
        root = ET.parse(source).getroot()
    else:
        root = ET.fromstring(source)

    packages = {}
    for package in root.iter('remotePackage'):
        path = package.get('path', '')
        if path.startswith('build-tools;'):
            kind = 'build-tools'
        elif path == 'platform-tools':
            kind = 'platform-tools'
        elif path.startswith('ndk;'):
            kind = 'ndk'
        elif path.startswith('platforms;android-'):
            kind = 'android-platform'
        else:
            continue
        revision = package.find('revision')
        channel = package.find('channelRef')
        if channel is not None and channel.get('ref') != 'channel-0':
            continue
        if revision is None or revision.find('preview') is not None:
            continue
        version = '.'.join(revision.findtext(part, '0') for part in ('major', 'minor', 'micro'))
        path_version = path.partition(';')[2]
        if kind in {'build-tools', 'ndk'} and path_version != version:
            continue
        archive = None
        for parent in package.findall('archives/archive'):
            candidate = parent.find('complete')
            if candidate is None:
                continue
            host = parent.findtext('host-os')
            url = candidate.findtext('url', '')
            is_linux = url.endswith('_linux.zip') or url.endswith('-linux.zip')
            is_platform_archive = kind == 'android-platform' and not host
            if is_platform_archive or (host is None or host == 'linux') and is_linux:
                archive = candidate
                break
        if archive is None:
            continue
        checksum = archive.find('checksum')
        size = archive.findtext('size')
        filename = archive.findtext('url', '')
        require(re.fullmatch(r'[A-Za-z0-9._-]+\.zip', filename), 'invalid SDK filename')
        require(checksum is not None and checksum.get('type') == 'sha1' and
                re.fullmatch('[0-9a-fA-F]{40}', (checksum.text or '').strip()) and int(size) > 0,
                f'missing SDK archive metadata for {path}')
        packages[(kind, path, version)] = {
            'path': path,
            'version': version,
            'url': REPOSITORY_XML.rsplit('/', 1)[0] + '/' + filename,
            'filename': filename,
            'sha1': checksum.text.strip().lower() if checksum is not None and checksum.get('type') == 'sha1' else '',
            'size': int(size) if size else 0,
        }
    return packages


def get_official_package(kind, version=None, source=None):
    packages = repository_packages(source)
    matching = [item for (package_kind, _, _), item in packages.items() if package_kind == kind]
    if version is not None:
        found = next((item for item in matching if item['version'] == version), None)
        require(found is not None, f'no stable official {kind} package {version}')
        return found
    require(bool(matching), f'no stable official {kind} package in repository2-3.xml')
    return max(matching, key=lambda item: tuple(map(int, item['version'].split('.'))))


def get_archive_package(path, source=None):
    packages = repository_packages(source)
    found = next((item for (_, package_path, _), item in packages.items() if package_path == path), None)
    require(found is not None, f'no stable official package {path}')
    return found


def verify_official_package(path, package):
    path = Path(path)
    require(path.stat().st_size == package['size'], 'official archive size mismatch')
    require(sha1(path) == package['sha1'], 'official archive SHA-1 mismatch')
    return path
