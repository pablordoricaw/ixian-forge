#!/usr/bin/env bash
# Claude Code status line: model | directory | git branch (* when dirty) | context used.
# Claude Code pipes the session as JSON on stdin. The coding agent configuration
# (agents/coding-agent-config.json) points statusLine here on every Local Host.
input=$(cat)
model=$(echo "$input" | jq -r '.model.display_name')
dir=$(echo "$input" | jq -r '.workspace.current_dir')
out="$model | $(basename "$dir")"
branch=$(git -C "$dir" --no-optional-locks symbolic-ref --short -q HEAD 2>/dev/null ||
  git -C "$dir" --no-optional-locks rev-parse --short HEAD 2>/dev/null)
if [ -n "$branch" ]; then
  [ -n "$(git -C "$dir" --no-optional-locks status --porcelain 2>/dev/null)" ] && branch="$branch*"
  out="$out | $branch"
fi
used=$(echo "$input" | jq -r '.context_window.used_percentage // empty')
[ -n "$used" ] && out="$out | ctx $(printf '%.0f' "$used")%"
echo "$out"
