#!/usr/bin/env bash
set -euo pipefail

repository="AndroidIDE-CN/AIDE-Plus-SDK"
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'

for attempt in 1 2 3; do
    git fetch origin main
    git switch --detach origin/main
    python3 -m packager index --repo "${repository}" --out index.json
    python3 -m packager check-index index.json
    git add -- index.json
    if git diff --cached --quiet; then
        echo 'index.json is current'
        exit 0
    fi
    git commit -m 'docs: 更新工具链索引'
    if git push origin HEAD:main; then
        exit 0
    fi
    if [[ "${attempt}" == 3 ]]; then
        echo 'index push failed after three fetch/rebuild attempts' >&2
        exit 1
    fi
done
