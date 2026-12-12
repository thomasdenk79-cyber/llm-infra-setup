#!/usr/bin/env bash
set -Eeuo pipefail
for work in /srv/edi-repos/devops/edi-ai-coding /srv/edi-repos/framework/edi-wiki-okf /srv/edi-repos/framework/edi-modernization-inventory-2026; do
 [[ -d "$work/.git" ]] || { echo "missing EDI snapshot: $work" >&2; continue; }
 printf '%s %s\n' "$work" "$(git -C "$work" rev-parse --short=12 HEAD)"
done
export KNOWLEDGE_DATABASE_URL_FILE="$HOME/.config/workstation-setup/credentials.env"
KNOWLEDGE_DATABASE_URL="$(python3 - <<'PY'
from pathlib import Path
for line in (Path.home()/'.config/workstation-setup/credentials.env').read_text().splitlines():
 if line.startswith('KNOWLEDGE_DATABASE_URL='):
  print(line.split('=',1)[1]);break
PY
)"
export KNOWLEDGE_DATABASE_URL
export KNOWLEDGE_REPOSITORIES=/srv/community-repos/hp-npu-openvino/config/repositories-p16.yaml
export KNOWLEDGE_INDEX_AI_URL=http://127.0.0.1:8095
export KNOWLEDGE_INDEX_EMBED_BATCH=32
/srv/community-repos/hp-npu-openvino/.venv/bin/python /srv/community-repos/hp-npu-openvino/scripts/knowledge-maint.py --incremental --prune
