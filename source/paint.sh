#!/bin/bash
# paint.sh <picture> <reference>...: one Codex run paints one picture
cd "$(dirname "$0")"; n=$1; shift; a=(); for r in "$@"; do a+=(-i "$r"); done; s=$SECONDS
timeout 560 codex exec --skip-git-repo-check --sandbox workspace-write -m gpt-6.3-astra -c model_reasoning_effort=medium -o "logs/$n.last.txt" "${a[@]}" -- "$(cat prompts/$n.txt)" < /dev/null > "logs/$n.log" 2>&1
echo "$n rc=$? $((SECONDS-s))s $(ls -la pics/$n.png 2>/dev/null | awk '{print $5}') $(cat logs/$n.last.txt 2>/dev/null | head -c 200)"
