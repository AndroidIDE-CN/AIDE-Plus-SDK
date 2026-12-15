"""Keep durable, version-specific attempts and reconcile build-failure issues."""
from datetime import datetime, timezone
import json
import os
import re
import subprocess
import sys

from . import REPO, ROOT, require, write_json
from .batch import MAX_ATTEMPTS

STATE = ROOT / 'failed.json'


def update(records, tag, run, reason, now):
    if not reason:
        records.pop(tag, None)
        return
    previous = records.get(tag, {})
    if previous.get('run') == run:
        return
    attempts = previous.get('attempts', 0) + 1
    records[tag] = {'attempts': attempts, 'date': now.isoformat(), 'run': run,
                    'reason': reason[:600], 'manual': attempts >= MAX_ATTEMPTS}


def gh(*args):
    return subprocess.check_output(['gh', *args, '--repo', REPO], encoding='utf-8')


def reconcile(tag, entry, run):
    title = f'[build-failure] {tag}'
    issues = json.loads(gh('issue', 'list', '--state', 'all', '--label', 'build-failure',
                           '--limit', '1000', '--json', 'number,state,title'))
    issue = next((i for i in issues if i['title'] == title), None)
    if not entry:
        if issue and issue['state'] == 'OPEN':
            gh('issue', 'close', str(issue['number']), '--comment', 'Published: ' + run)
    elif entry['manual']:
        body = f"{tag} failed ({entry['attempts']} attempts). {entry['run']}\n\n    {entry['reason']}"
        if issue:
            if issue['state'] == 'CLOSED':
                gh('issue', 'reopen', str(issue['number']))
            gh('issue', 'comment', str(issue['number']), '--body', body)
        else:
            gh('label', 'create', 'build-failure', '--color', 'b60205', '--force')
            gh('issue', 'create', '--label', 'build-failure', '--title', title, '--body', body)


def main():
    tag = os.environ['AIDE_KIND'] + '-' + os.environ['AIDE_VERSION']
    require(re.fullmatch(r'(build|platform)-tools-[0-9]+\.[0-9]+\.[0-9]+', tag), 'invalid tag')
    run = f"https://github.com/{REPO}/actions/runs/{os.environ['GITHUB_RUN_ID']}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}"
    records = json.loads(STATE.read_text(encoding='utf-8'))
    if sys.argv[1] == 'record':
        reason = ''
        for stage in ('build', 'smoke', 'publish'):
            status = os.environ[stage.upper() + '_RESULT']
            if status != 'success':
                reason = f'{stage}: ' + (os.environ.get(stage.upper() + '_ERROR') or status)
                break
        update(records, tag, run, reason, datetime.now(timezone.utc))
        write_json(STATE, dict(sorted(records.items())))
        print(tag, reason or 'published', run)
    elif sys.argv[1] == 'issues':
        reconcile(tag, records.get(tag), run)


if __name__ == '__main__':
    main()
