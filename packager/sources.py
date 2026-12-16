"""Resolve native tools against real AOSP tags and their development/sdk templates."""
from pathlib import Path
import re
import subprocess
import urllib.request

from . import require

DEVELOPMENT = 'https://android.googlesource.com/platform/development'
LEVELS = 'https://source.android.com/docs/setup/reference/build-numbers?hl=en'
HISTORY = 'https://developer.android.com/tools/releases/platform-tools?hl=en'
ANDROID = re.compile(r'android-(\d+)\.(\d+)\.(\d+)_r(\d+)')
PLATFORM = re.compile(r'platform-tools-(\d+\.\d+\.\d+)')
TEMPLATES = {'build-tools': 'sdk/build_tools_source.prop_template',
             'platform-tools': 'sdk/plat_tools_source.prop_template'}
SOURCE_REVISION = re.compile(r'(\d+\.\d+\.\d+)(?:[ -](?:rc|beta|alpha)\d+)?')


def version_key(version):
    return tuple(map(int, version.split('.')))


def page(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read().decode('utf-8')


def api_levels(html):
    levels = {}
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', html, re.S):
        cells = [re.sub('<[^>]+>', '', c).strip() for c in re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S)]
        if len(cells) < 4 or not (api := re.fullmatch(r'API level (\d+)', cells[2])):
            continue
        # The fourth column distinguishes 12L (12.1) from 12 (12.0).
        release = cells[3] if cells[3] != '-' else cells[1]
        if re.fullmatch(r'\d+(?:\.\d+)*', release):
            levels[(version_key(release) + (0,))[:2]] = int(api[1])
    require(levels, 'Android build numbers page contains no API levels')
    return levels


def history(html, current):
    # The XML retains only the latest platform-tools. Never let release notes
    # promote a canary in the current series ahead of channel-0.
    versions = set()
    for title, body in re.findall(r'<h[34]\b[^>]*>(.*?)</h[34]>(.*?)(?=<h[34]\b|\Z)', html, re.S):
        match = re.fullmatch(r'(\d+\.\d+\.\d+)(?:\s+\([^)]*\))?', title.strip())
        if match and version_key(match[1])[0] < version_key(current)[0] and not re.search(
                r'<strong>\s*(?:canary|preview|beta|RC)\b', body, re.I):
            versions.add(match[1])
    require(versions, 'Google platform-tools revision history is empty')
    return versions


def revision(text, api):
    revisions = re.findall(r'^Pkg\.Revision\s*=\s*([^\r\n]+)', text, re.M)
    require(len(revisions) == 1, 'missing or ambiguous AOSP template revision')
    return revisions[0].strip().replace('${PLATFORM_SDK_VERSION}', str(api))


def nearest_project_tag(requested, available, api_levels=None):
    """Use the nearest compatible project tag, preferring the matching SDK API line."""
    available = set(available)
    if requested in available:
        return requested
    if android := ANDROID.fullmatch(requested):
        target = tuple(map(int, android.groups()))
        candidates = []
        for tag in available:
            if match := ANDROID.fullmatch(tag):
                key = tuple(map(int, match.groups()))
                if key[0] == target[0] and key <= target:
                    candidates.append((key, tag))
        return max(candidates)[1] if candidates else requested
    if platform := PLATFORM.fullmatch(requested):
        target = version_key(platform[1])
        candidates = []
        for tag in available:
            if match := PLATFORM.fullmatch(tag):
                key = version_key(match[1])
                if key[0] == target[0] and key <= target:
                    candidates.append((key, tag))
        if candidates:
            return max(candidates)[1]
        # Project repositories often carry Android release tags instead of
        # platform-tools tags. Match the component's API level to its Android
        # release line before declaring that a project source is unavailable.
        if api_levels:
            releases = {release for release, api in api_levels.items() if api == target[0]}
            android_candidates = []
            for tag in available:
                if match := ANDROID.fullmatch(tag):
                    key = tuple(map(int, match.groups()))
                    if key[:2] in releases:
                        android_candidates.append((key, tag))
            if android_candidates:
                return max(android_candidates)[1]
            # Some repositories stop tagging intermediate API releases. Use
            # the newest source tag from the same Android major that does not
            # exceed the requested API (for example Android 12.0 for API 32).
            android_major = max((release[0] for release in releases), default=0)
            earlier_releases = {release for release, api in api_levels.items()
                                if release[0] == android_major and api <= target[0]}
            compatible = []
            for tag in available:
                if match := ANDROID.fullmatch(tag):
                    key = tuple(map(int, match.groups()))
                    if key[:2] in earlier_releases:
                        compatible.append((api_levels[key[:2]], key, tag))
            return max(compatible)[2] if compatible else requested
        return requested
    return requested


def candidates(work, kind, major):
    """Fetch trees once per distinct commit, then just the needed template blobs."""
    work = Path(work)
    work.mkdir(exist_ok=True, parents=True)

    def git(*args):
        return subprocess.check_output(['git', '-C', work, *args], text=True).strip()

    if not (work / '.git').exists():
        git('init', '-q')
        git('remote', 'add', 'origin', DEVELOPMENT)
    require(git('remote', 'get-url', 'origin') == DEVELOPMENT, 'unexpected template origin')
    levels = api_levels(page(LEVELS))
    refs = git('ls-remote', '--tags', 'origin', 'android-*', 'platform-tools-*')
    commits = {}
    for line in refs.splitlines():
        sha, ref = line.split()
        tag = ref.removeprefix('refs/tags/').removesuffix('^{}')
        if android := ANDROID.fullmatch(tag):
            api = levels.get(tuple(map(int, android.groups()[:2])))
            if not api or api != major:
                continue
        elif kind == 'platform-tools' and (pt := PLATFORM.fullmatch(tag)) and version_key(pt[1])[0] == major:
            api = major
        else:
            continue
        commits[tag] = (sha, api)  # peeled ref follows annotated tag
    require(commits, f'no AOSP release tags for {kind} {major}')
    unique = {sha: tag for tag, (sha, _) in commits.items()}
    git('fetch', '-q', '--depth=1', '--no-tags', '--filter=blob:none', 'origin',
        *['refs/tags/' + tag for tag in unique.values()])
    blobs = {}
    for sha in unique:
        tree = git('ls-tree', sha, TEMPLATES[kind])
        if tree:
            blobs[sha] = tree.split()[2]
    require(blobs, f'no {TEMPLATES[kind]} for {major}')
    git('-c', 'fetch.negotiationAlgorithm=noop', 'fetch', '-q', '--no-tags', '--no-write-fetch-head',
        '--filter=blob:none', 'origin', *sorted(set(blobs.values())))
    texts = {blob: git('cat-file', 'blob', blob) for blob in set(blobs.values())}
    for tag, (sha, api) in commits.items():
        if sha in blobs:
            template = revision(texts[blobs[sha]], api)
            # Android 9 release tags retain "28.0.0 rc1" in the template.
            # This is source provenance, not the official channel-0 revision.
            if SOURCE_REVISION.fullmatch(template):
                yield {'tag': tag, 'template': template, 'api': api, 'development': sha}


def nearest(version, choices):
    major, minor, micro = version_key(version)

    def source_key(item):
        match = SOURCE_REVISION.fullmatch(item['template'])
        require(match is not None, f'invalid AOSP template {item["template"]}')
        return version_key(match[1])

    def priority(item):
        _, y, z = source_key(item)
        tag = item['tag']
        android = ANDROID.fullmatch(tag)
        order = tuple(map(int, android.groups())) if android else version_key(PLATFORM.fullmatch(tag)[1])
        return -abs(minor - y), -abs(micro - z), not android, order

    eligible = [c for c in choices if source_key(c)[0] == major]
    require(eligible, f'no stable AOSP template in the same major as {version}')
    return max(eligible, key=priority)
