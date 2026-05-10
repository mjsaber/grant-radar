#!/usr/bin/env bash
# Sync grant-radar to a remote host and run the pipeline.
#
# Usage:
#   ./deploy.sh sync       # rsync source
#   ./deploy.sh setup      # sync + init storage + import profile
#   ./deploy.sh seed       # rsync local historical DB + raw files to remote
#   ./deploy.sh run        # fetch live + score + export on remote
#   ./deploy.sh all        # sync + run
#   ./deploy.sh pull       # rsync rendered dashboard back to local
#   ./deploy.sh ssh        # open an interactive shell on remote at repo dir
#   ./deploy.sh serve      # install + start systemd dashboard server on :2026
#   ./deploy.sh restart    # restart dashboard service (after a fresh export)
#   ./deploy.sh url        # print current Cloudflare quick tunnel public URL
#
# Env overrides:
#   GRANT_RADAR_HOST       default: root@87.99.144.30
#   GRANT_RADAR_REMOTE_DIR default: /opt/grant-radar
#   GRANT_RADAR_REMOTE_ENV default: test (CLI gates --env prod fetch/score/export)
#   GRANT_RADAR_PROFILE    default: latest .grant-radar/test/profile-builds/*.json

set -euo pipefail

HOST="${GRANT_RADAR_HOST:-root@87.99.144.30}"
REMOTE_DIR="${GRANT_RADAR_REMOTE_DIR:-/opt/grant-radar}"
REMOTE_ENV="${GRANT_RADAR_REMOTE_ENV:-test}"
LOCAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

remote() {
    ssh -o BatchMode=yes "$HOST" "$@"
}

remote_cli() {
    remote "cd ${REMOTE_DIR} && PYTHONPATH=src python3 -m grant_radar.cli $* --repo-root . --env ${REMOTE_ENV}"
}

latest_profile() {
    if [[ -n "${GRANT_RADAR_PROFILE:-}" ]]; then
        echo "$GRANT_RADAR_PROFILE"
        return
    fi
    ls -1t "${LOCAL_DIR}"/.grant-radar/test/profile-builds/*.json 2>/dev/null | head -1
}

cmd_sync() {
    echo "[sync] ${LOCAL_DIR} -> ${HOST}:${REMOTE_DIR}"
    remote "mkdir -p ${REMOTE_DIR}"
    rsync -az --delete \
        --exclude '.git/' \
        --exclude '__pycache__/' \
        --exclude '.grant-radar/' \
        --exclude '*.pyc' \
        --exclude '.pytest_cache/' \
        --exclude '.superpowers/' \
        "${LOCAL_DIR}/" "${HOST}:${REMOTE_DIR}/"
}

cmd_setup() {
    cmd_sync
    echo "[setup] init ${REMOTE_ENV} storage"
    remote_cli "init-storage"

    local profile_path
    profile_path="$(latest_profile)"
    if [[ -z "$profile_path" || ! -f "$profile_path" ]]; then
        echo "[setup] no profile JSON found; skipping import" >&2
        echo "[setup] set GRANT_RADAR_PROFILE=/path/to/profile.json or build one locally" >&2
        return
    fi
    echo "[setup] import profile $(basename "$profile_path")"
    local remote_profile_dir="${REMOTE_DIR}/.grant-radar/${REMOTE_ENV}"
    local remote_profile="${remote_profile_dir}/$(basename "$profile_path")"
    remote "mkdir -p ${remote_profile_dir}"
    rsync -a "$profile_path" "${HOST}:${remote_profile}"
    remote_cli "profile import --profile-json ${remote_profile}"
}

cmd_seed() {
    local local_db="${LOCAL_DIR}/.grant-radar/test/grant-radar.sqlite3"
    local local_raw="${LOCAL_DIR}/.grant-radar/test/raw/"
    if [[ ! -f "$local_db" ]]; then
        echo "[seed] no local DB at ${local_db}; build it locally first" >&2
        return 1
    fi
    local remote_state="${REMOTE_DIR}/.grant-radar/${REMOTE_ENV}"
    echo "[seed] $local_db -> ${HOST}:${remote_state}/grant-radar.sqlite3"
    remote "mkdir -p ${remote_state}"
    rsync -az "$local_db" "${HOST}:${remote_state}/grant-radar.sqlite3"
    if [[ -d "$local_raw" ]]; then
        echo "[seed] sync raw payloads"
        rsync -az "$local_raw" "${HOST}:${remote_state}/raw/"
    fi
}

cmd_run() {
    local stamp
    stamp="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "[run] fetch live opportunities (${stamp})"
    remote_cli "live-opportunities fetch --sources grants_gov"
    echo "[run] score match dossiers"
    remote_cli "match-dossiers score --generated-at ${stamp}"
    echo "[run] export dashboard"
    remote_cli "dashboard export --sort-by total_score"
}

cmd_pull() {
    local dest="${LOCAL_DIR}/.grant-radar/remote-snapshot/dashboard"
    mkdir -p "$dest"
    echo "[pull] ${HOST}:${REMOTE_DIR}/.grant-radar/${REMOTE_ENV}/dashboard/ -> $dest/"
    rsync -az "${HOST}:${REMOTE_DIR}/.grant-radar/${REMOTE_ENV}/dashboard/" "$dest/"
    echo "[pull] open file://$dest/grant-radar-dashboard.html"
}

cmd_ssh() {
    ssh -t "$HOST" "cd ${REMOTE_DIR} && exec \$SHELL -l"
}

cmd_serve() {
    local unit_local="${LOCAL_DIR}/scripts/grant-radar-dashboard.service"
    if [[ ! -f "$unit_local" ]]; then
        echo "[serve] missing $unit_local" >&2
        return 1
    fi
    echo "[serve] install systemd unit"
    scp "$unit_local" "${HOST}:/etc/systemd/system/grant-radar-dashboard.service"
    remote "systemctl daemon-reload && systemctl enable --now grant-radar-dashboard"
    remote "systemctl is-active grant-radar-dashboard"
}

cmd_restart() {
    remote "systemctl restart grant-radar-dashboard && systemctl is-active grant-radar-dashboard"
}

cmd_url() {
    local hostname
    hostname="$(remote "curl -s http://127.0.0.1:20241/quicktunnel" \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["hostname"])')"
    echo "https://${hostname}/grant-radar-dashboard.html"
}

usage() {
    sed -n '2,20p' "${BASH_SOURCE[0]}"
}

main() {
    case "${1:-help}" in
        sync) cmd_sync ;;
        setup) cmd_setup ;;
        seed) cmd_seed ;;
        run) cmd_run ;;
        all) cmd_sync; cmd_run ;;
        pull) cmd_pull ;;
        ssh) cmd_ssh ;;
        serve) cmd_serve ;;
        restart) cmd_restart ;;
        url) cmd_url ;;
        help|-h|--help) usage ;;
        *) echo "unknown command: $1" >&2; usage; exit 2 ;;
    esac
}

main "$@"
