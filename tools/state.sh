#!/usr/bin/env bash
# Keep the SQLite database between scheduled runs on the `state` branch (one commit, replaced each run).
#   tools/state.sh pull   -> data/joe.sqlite3 from origin/state (no-op if the branch does not exist yet)
#   tools/state.sh push   -> compact the DB and replace origin/state with it
set -euo pipefail
cd "$(dirname "$0")/.."
DB=data/joe.sqlite3
mkdir -p data
case "${1:-}" in
  pull)
    if git fetch -q --depth 1 origin state 2>/dev/null; then
      git show FETCH_HEAD:joe.sqlite3 > "$DB"
      echo "pulled state ($(du -h "$DB" | cut -f1))"
    else
      echo "no state branch yet"
    fi
    ;;
  push)
    python3 - <<'EOF'
import sqlite3
c = sqlite3.connect("data/joe.sqlite3")
c.execute("UPDATE http_cache SET body=NULL")
c.execute("DELETE FROM requests WHERE ts < datetime('now','-60 days')")
c.commit(); c.execute("VACUUM"); c.close()
EOF
    tmp=$(mktemp -d)
    cp "$DB" "$tmp/joe.sqlite3"
    ( cd "$tmp" && git init -q -b state && git add joe.sqlite3 \
      && git -c user.name="Bhavuk Jain" -c user.email="30781681+bhavukj100@users.noreply.github.com" commit -qm "state $(date -u +%FT%TZ)" )
    git fetch -q "$tmp" state:refs/remotes/local-state
    git push -q -f origin refs/remotes/local-state:refs/heads/state
    git update-ref -d refs/remotes/local-state
    rm -rf "$tmp"
    echo "pushed state ($(du -h "$DB" | cut -f1))"
    ;;
  *) echo "usage: $0 pull|push"; exit 1 ;;
esac
