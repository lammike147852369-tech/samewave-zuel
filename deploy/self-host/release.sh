#!/bin/bash
# Install, roll back or list 同频 Campus releases. Runs on the VM as root; started from the Mac by
# deploy/deploy.sh and deploy/rollback.sh. It never prints the env file's values.
#
#   release.sh deploy <commit> <tarball>   unpack, install packages, back up the database, migrate,
#                                          collectstatic, switch `current`, restart, health check;
#                                          if the health check fails it switches back by itself
#   release.sh rollback [release]          switch `current` to the given (or the previous) release
#   release.sh list                        show releases, newest first, and which one is live
set -euo pipefail
export LC_ALL=C.UTF-8  # the Mac sends LC_CTYPE=UTF-8, which Ubuntu does not know

APP_USER=samewave
APP_HOME=/srv/samewave
RELEASES=$APP_HOME/releases
CURRENT=$APP_HOME/current
VENV=$APP_HOME/venv
ENV_FILE="${SAMEWAVE_ENV_FILE:-/etc/samewave/samewave.env}"
LOCK_FILE="${SAMEWAVE_LOCK_FILE:-/run/samewave-release.lock}"
SOCKET=/run/samewave/gunicorn.sock
DB_BACKUPS=/var/backups/samewave
KEEP=5
DOMAIN=""

step() { printf '\n== %s ==\n' "$*"; }

# The site address is not secret; read only DJANGO_ALLOWED_HOSTS as plain text without shell evaluation.
read_domain() {
  python3 -c '
import re
import sys

env_file = sys.argv[1]
host_value = None
try:
    with open(env_file, "r", encoding="utf-8", newline="\n") as fh:
        for raw_line in fh:
            line = raw_line[:-1] if raw_line.endswith("\n") else raw_line
            stripped = line.lstrip(" \t")
            if not stripped or stripped.startswith("#") or stripped.startswith(";"):
                continue
            if re.match(r"^export[ \t]+", stripped):
                stripped = re.sub(r"^export[ \t]+", "", stripped, count=1)
            if "=" not in stripped:
                continue
            key, val = stripped.split("=", 1)
            if key.strip(" \t") == "DJANGO_ALLOWED_HOSTS":
                host_value = val
except OSError:
    sys.stderr.write("Unable to read DJANGO_ALLOWED_HOSTS from env file.\n")
    sys.exit(1)

if host_value is None:
    sys.stderr.write("Missing DJANGO_ALLOWED_HOSTS in env file.\n")
    sys.exit(1)

cleaned = host_value.strip(" \t")
if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("\"", "\x27"):
    cleaned = cleaned[1:-1]

first_host = cleaned.split(",", 1)[0].strip(" \t")
if not first_host or not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*", first_host):
    sys.stderr.write("Invalid DJANGO_ALLOWED_HOSTS in env file.\n")
    sys.exit(1)

print(first_host)
' "$ENV_FILE"
}

ENV_LOADER_PY='
import os
import re
import sys

if len(sys.argv) < 4:
    sys.stderr.write("Usage: env_loader <env_file> <workdir> <cmd> [args...]\n")
    sys.exit(1)

env_file = sys.argv[1]
workdir = sys.argv[2]
cmd = sys.argv[3:]
env = dict(os.environ)

try:
    with open(env_file, "r", encoding="utf-8", newline="\n") as fh:
        for lineno, raw_line in enumerate(fh, 1):
            line = raw_line.rstrip("\r\n")
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith(";"):
                continue
            if re.match(r"^export[ \t]+", stripped):
                stripped = re.sub(r"^export[ \t]+", "", stripped, count=1)
            if "=" not in stripped:
                sys.stderr.write(f"Invalid env entry at line {lineno}.\n")
                sys.exit(1)
            key, raw_val = stripped.split("=", 1)
            key = key.strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                sys.stderr.write(f"Invalid env variable name at line {lineno}.\n")
                sys.exit(1)
            val = raw_val.strip()
            if len(val) >= 2 and val[0] == "\"" and val[-1] == "\"":
                inner = val[1:-1]
                out = []
                i = 0
                n = len(inner)
                while i < n:
                    ch = inner[i]
                    if ch == "\\" and i + 1 < n:
                        nxt = inner[i + 1]
                        if nxt == "n":
                            out.append("\n")
                            i += 2
                            continue
                        if nxt in ("\"", "\\", "$", "`"):
                            out.append(nxt)
                            i += 2
                            continue
                    out.append(ch)
                    i += 1
                val = "".join(out)
            elif len(val) >= 2 and val[0] == "\x27" and val[-1] == "\x27":
                val = val[1:-1]
            env[key] = val
except OSError:
    sys.stderr.write("Unable to read env file.\n")
    sys.exit(1)

os.chdir(workdir)
os.execvpe(cmd[0], cmd, env)
'

run_with_env() {
  local env_file="$1" workdir="$2"
  shift 2
  python3 -c "$ENV_LOADER_PY" "$env_file" "$workdir" "$@"
}

as_app() {  # run a command as the app user with the production settings loaded without shell evaluation
  local workdir="$1"
  shift
  sudo -u "$APP_USER" env -i PATH=/usr/bin:/bin HOME="$APP_HOME" LC_ALL=C.UTF-8 \
    python3 -c "$ENV_LOADER_PY" "$ENV_FILE" "$workdir" "$@"
}

acquire_lock() {
  local old_umask
  mkdir -p "$(dirname "$LOCK_FILE")"
  old_umask="$(umask)"
  umask 077
  exec 9>"$LOCK_FILE"
  umask "$old_umask"
  chmod 600 "$LOCK_FILE" 2>/dev/null || true
  if command -v flock >/dev/null 2>&1; then
    flock -n 9 || { echo "Another release or rollback is already running."; exit 1; }
  else
    python3 -c '
import fcntl
import sys

try:
    fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(1)
' || { echo "Another release or rollback is already running."; exit 1; }
  fi
}

live_release() { [ -L "$CURRENT" ] && basename "$(readlink -f "$CURRENT")" || true; }

switch_to() {  # atomic: a new symlink is renamed over the old one
  ln -sfn "$RELEASES/$1" "$APP_HOME/current.new"
  mv -Tf "$APP_HOME/current.new" "$CURRENT"
  systemctl restart samewave
  systemctl restart samewave-video  # the video worker runs the same release
}

healthy() {  # the student page and the admin login must answer 200 through gunicorn's socket
  local path code
  for _ in $(seq 1 30); do [ -S "$SOCKET" ] && break; sleep 1; done
  for path in / /admin/login/; do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 --unix-socket "$SOCKET" \
      -H "Host: $DOMAIN" -H 'X-Forwarded-Proto: https' "http://localhost$path" || true)"
    echo "  $path -> $code"
    [ "$code" = 200 ] || return 1
  done
}

prune() {  # keep the newest $KEEP releases, never the live one
  local live; live="$(live_release)"
  find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort -r | tail -n +$((KEEP + 1)) |
    while read -r old; do [ "$old" = "$live" ] || { rm -rf "${RELEASES:?}/$old"; echo "  removed old release $old"; }; done
  find "$DB_BACKUPS" -maxdepth 1 -name 'pre-deploy-*.dump' -printf '%f\n' 2>/dev/null | sort -r | tail -n +$((KEEP + 1)) |
    while read -r old; do rm -f "${DB_BACKUPS:?}/$old"; done
}

deploy() {
  local commit="$1" tarball="$2" name previous
  acquire_lock
  DOMAIN="$(read_domain)"
  [[ "$commit" =~ ^[0-9a-f]{7,40}$ ]] || { echo "Bad commit id."; exit 1; }
  [ -f "$tarball" ] || { echo "Missing $tarball."; exit 1; }
  # Square videos need ffmpeg and the video worker (setup.sh installs both on a new server).
  if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null || ! systemctl cat samewave-video >/dev/null 2>&1; then
    echo "ffmpeg or the samewave-video service is missing; install ffmpeg and deploy/self-host/samewave-video.service first."; exit 1
  fi
  name="$(date -u +%Y%m%d-%H%M%S)-$commit"
  previous="$(live_release)"

  step "Unpack release $name"
  install -d -o "$APP_USER" -g "$APP_USER" -m 750 "$RELEASES/$name"
  tar --warning=no-unknown-keyword -xzf "$tarball" -C "$RELEASES/$name" --no-same-owner
  find "$RELEASES/$name" -name '._*' -delete  # macOS metadata files, if any slipped in
  rm -f "$tarball"
  chown -R "$APP_USER:$APP_USER" "$RELEASES/$name"
  chmod -R u+rwX,g+rX,g-w,o-rwx "$RELEASES/$name"
  [ -f "$RELEASES/$name/frontend/out/index.html" ] || { echo "The release has no built frontend."; exit 1; }

  step "Python packages"
  [ -x "$VENV/bin/python" ] || sudo -u "$APP_USER" python3 -m venv "$VENV"
  sudo -u "$APP_USER" "$VENV/bin/pip" install -q --no-cache-dir --disable-pip-version-check \
    -r "$RELEASES/$name/server/requirements.lock" -r "$RELEASES/$name/server/requirements-production.txt"
  "$VENV/bin/python" -c 'import django, gunicorn, psycopg; print("Django", django.get_version())'

  step "Database backup before migrating"
  install -d -o root -g root -m 700 "$DB_BACKUPS"
  # Intended: pg_dump runs as postgres, but root (this script) writes the file, because the backup
  # folder is root-only (700) and the postgres user must not be able to write or read it.
  # shellcheck disable=SC2024
  sudo -u postgres pg_dump -Fc samewave > "$DB_BACKUPS/pre-deploy-$name.dump"
  chmod 600 "$DB_BACKUPS/pre-deploy-$name.dump"
  echo "  $(stat -c %s "$DB_BACKUPS/pre-deploy-$name.dump") bytes  $DB_BACKUPS/pre-deploy-$name.dump"

  step "Migrate, collect static files, check"
  as_app "$RELEASES/$name/django_project" "$VENV/bin/python" manage.py migrate --noinput
  as_app "$RELEASES/$name/django_project" "$VENV/bin/python" manage.py collectstatic --noinput -v 0
  as_app "$RELEASES/$name/django_project" "$VENV/bin/python" manage.py check --deploy

  step "Switch to the new release and restart"
  switch_to "$name"
  if healthy; then
    echo "Live: $name"
  else
    echo "Health check FAILED for $name."
    if [ -n "$previous" ] && [ -d "$RELEASES/$previous" ]; then
      echo "Switching back to $previous (database migrations are not undone; backup: $DB_BACKUPS/pre-deploy-$name.dump)."
      switch_to "$previous"
      healthy || echo "The previous release is not healthy either; check: journalctl -u samewave -n 100"
    else
      echo "No previous release to switch back to; check: journalctl -u samewave -n 100"
    fi
    exit 1
  fi

  step "Clean up"
  prune
  systemctl is-active samewave samewave-video caddy postgresql
  free -m | sed -n '1,2p'
}

rollback() {
  local target="${1:-}" live
  acquire_lock
  DOMAIN="$(read_domain)"
  live="$(live_release)"
  if [ -z "$target" ]; then
    # "previous" means the newest release older than the live one
    target="$(find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort -r | awk -v live="$live" 'found {print; exit} $0 == live {found = 1}')"
  fi
  [[ "$target" =~ ^[0-9]{8}-[0-9]{6}-[0-9a-f]{7,40}$ ]] && [ -d "$RELEASES/$target" ] || { echo "No such release: '${target}'."; list; exit 1; }
  step "Roll back from $live to $target"
  switch_to "$target"
  healthy || { echo "Health check FAILED after rollback; check: journalctl -u samewave -n 100"; exit 1; }
  echo "Live: $target (database migrations were not undone)."
}

list() {
  local live; live="$(live_release)"
  find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort -r |
    while read -r r; do if [ "$r" = "$live" ]; then echo "* $r (live)"; else echo "  $r"; fi; done
}

main() {
  [ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)."; exit 1; }
  case "${1:-}" in
    deploy) [ $# -eq 3 ] || { echo "Usage: release.sh deploy <commit> <tarball>"; exit 1; }; deploy "$2" "$3" ;;
    rollback) rollback "${2:-}" ;;
    list) list ;;
    *) echo "Usage: release.sh deploy <commit> <tarball> | rollback [release] | list"; exit 1 ;;
  esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
