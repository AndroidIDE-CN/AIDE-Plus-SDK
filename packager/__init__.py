"""Build AOSP host tools for aarch64 Android."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / 'sources.json').read_text(encoding='utf-8'))
REPO = 'AndroidIDE-CN/AIDE-Plus-SDK'
API = 28
KINDS = ('build-tools', 'platform-tools')
TOOLS = {'build-tools': 'aapt aapt2 aidl zipalign dexdump split-select'.split(),
         'platform-tools': 'adb fastboot sqlite3 etc1tool hprof-conv mke2fs make_f2fs make_f2fs_casefold'.split()}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
