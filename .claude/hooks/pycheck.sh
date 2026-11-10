#!/bin/sh
# PostToolUse hook: cheap syntax check of an edited .py file. No tests, no network.
f=$(/usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null)
case "$f" in
  *.py)
    out=$(PYTHONDONTWRITEBYTECODE=1 "${CLAUDE_PROJECT_DIR:-.}/.venv/bin/python" -B -c 'import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])' "$f" 2>&1) \
      || { echo "Syntax error in $f: $out" >&2; exit 2; }
    ;;
esac
exit 0
