#!/usr/bin/env bash
# Runs hooks/watch_hook.py with the first Python that works (find-python.sh).
# Without one it refuses a watch_tasks call that would start a watch or fetch a token, and is
# otherwise silent: nothing would check the task, and nothing would keep the token from Claude.

set -u

# A parameter expansion rather than dirname: the hook must not depend on more of PATH than it needs.
HOOKS_DIR="${BASH_SOURCE[0]%[/\\]*}"  # either separator: Windows passes backslash paths
[[ "$HOOKS_DIR" != "${BASH_SOURCE[0]}" ]] || HOOKS_DIR=.
# shellcheck source=find-python.sh
source "$HOOKS_DIR/find-python.sh" 2>/dev/null || exit 0
if [[ -z "${PYTHON:-}" ]]; then
  IFS= read -r -d '' payload || true
  before='"hook_event_name"[[:space:]]*:[[:space:]]*"PreToolUse"'
  starts='"needToken"[[:space:]]*:[[:space:]]*true|"keys"[[:space:]]*:[[:space:]]*\[[[:space:]]*"'
  if [[ "$payload" =~ $before && "$payload" =~ $starts ]]; then
    printf '%s' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Nothing is being watched. The Minions watch needs Python 3.8 or newer, and none was found on this computer. Tell the user that, and to install it from python.org and then run /minions:watch again. Do not retry."}}'
  fi
  exit 0
fi

if [[ -n "${CLAUDE_PLUGIN_ROOT:-}" ]]; then
  PLUGIN_ROOT="$CLAUDE_PLUGIN_ROOT"
else
  PLUGIN_ROOT="$(cd "$(dirname "$0")/.." 2>/dev/null && pwd)" || exit 0
fi

exec "$PYTHON" "$PLUGIN_ROOT/hooks/watch_hook.py" "$PLUGIN_ROOT"
