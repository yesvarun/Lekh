#!/usr/bin/env bash
# Commit and push the data branch (called by lekh.py after each stage).
# Keeps the branch small: once it has 40+ commits it is squashed to a single commit.
cd "$GITHUB_WORKSPACE/data" || exit 0
git add -A
git commit -qm "$1" || exit 0
if [ "$(git rev-list --count HEAD 2>/dev/null || echo 0)" -gt 40 ]; then
  git checkout -q --orphan squashed && git commit -qm "Lekh data (squashed): $1" && git branch -M data
  git push -qf origin data
else
  for i in 1 2 3; do git push -q origin data && break; sleep 5; git pull -q --rebase origin data || true; done
fi
