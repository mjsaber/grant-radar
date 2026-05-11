#!/usr/bin/env bash
# Manage the Cloudflare named tunnel for grant-radar.
#
# Reads credentials from ~/.config/grant-radar/cloudflare.env:
#   CF_API_TOKEN, CF_ACCOUNT_ID, CF_ZONE_ID, CF_HOSTNAME
#
# Usage:
#   ./scripts/cloudflare-tunnel.sh create   # create tunnel, bind hostname, install on remote
#   ./scripts/cloudflare-tunnel.sh status   # show tunnel + DNS state
#   ./scripts/cloudflare-tunnel.sh destroy  # remove DNS, delete tunnel, uninstall remote service

set -euo pipefail

CF_ENV="${CF_ENV:-$HOME/.config/grant-radar/cloudflare.env}"
HOST="${GRANT_RADAR_HOST:-root@87.99.144.30}"
TUNNEL_NAME="${GRANT_RADAR_TUNNEL_NAME:-grant-radar}"
UPSTREAM_PORT="${GRANT_RADAR_UPSTREAM_PORT:-2026}"

if [[ ! -r "$CF_ENV" ]]; then
    echo "missing $CF_ENV (CF_API_TOKEN, CF_ACCOUNT_ID, CF_ZONE_ID, CF_HOSTNAME)" >&2
    exit 1
fi
source "$CF_ENV"

cf_api() {
    curl -s -H "Authorization: Bearer $CF_API_TOKEN" "$@"
}

tunnel_id_by_name() {
    cf_api "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel?name=$TUNNEL_NAME&is_deleted=false" \
        | python3 -c "import json,sys; rs=json.load(sys.stdin).get('result') or []; print(rs[0]['id'] if rs else '')"
}

cmd_create() {
    local tunnel_id
    tunnel_id="$(tunnel_id_by_name)"
    if [[ -n "$tunnel_id" ]]; then
        echo "[create] tunnel $TUNNEL_NAME already exists ($tunnel_id)"
    else
        local secret
        secret="$(openssl rand -base64 32)"
        echo "[create] creating tunnel $TUNNEL_NAME"
        tunnel_id="$(cf_api -X POST -H 'Content-Type: application/json' \
            --data "{\"name\":\"$TUNNEL_NAME\",\"tunnel_secret\":\"$secret\",\"config_src\":\"cloudflare\"}" \
            "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel" \
            | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['result']['id']) if d['success'] else sys.exit(f'error: {d[\"errors\"]}')")"
        echo "[create] tunnel id $tunnel_id"
    fi

    echo "[create] upserting ingress -> http://localhost:$UPSTREAM_PORT"
    cf_api -X PUT -H 'Content-Type: application/json' \
        --data "{\"config\":{\"ingress\":[{\"hostname\":\"$CF_HOSTNAME\",\"service\":\"http://localhost:$UPSTREAM_PORT\"},{\"service\":\"http_status:404\"}]}}" \
        "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel/$tunnel_id/configurations" \
        | python3 -c "import json,sys; d=json.load(sys.stdin); print('[create] ingress ok' if d['success'] else sys.exit(f'[create] ingress error: {d[\"errors\"]}'))"

    echo "[create] upserting DNS $CF_HOSTNAME -> $tunnel_id.cfargotunnel.com (proxied)"
    local existing_id
    existing_id="$(cf_api "https://api.cloudflare.com/client/v4/zones/$CF_ZONE_ID/dns_records?name=$CF_HOSTNAME" \
        | python3 -c "import json,sys; rs=[r for r in json.load(sys.stdin)['result'] if r['type'] in ('A','AAAA','CNAME')]; print(rs[0]['id'] if rs else '')")"
    if [[ -n "$existing_id" ]]; then
        cf_api -X PUT -H 'Content-Type: application/json' \
            --data "{\"type\":\"CNAME\",\"name\":\"$CF_HOSTNAME\",\"content\":\"$tunnel_id.cfargotunnel.com\",\"proxied\":true,\"ttl\":1}" \
            "https://api.cloudflare.com/client/v4/zones/$CF_ZONE_ID/dns_records/$existing_id" > /dev/null
    else
        cf_api -X POST -H 'Content-Type: application/json' \
            --data "{\"type\":\"CNAME\",\"name\":\"$CF_HOSTNAME\",\"content\":\"$tunnel_id.cfargotunnel.com\",\"proxied\":true,\"ttl\":1}" \
            "https://api.cloudflare.com/client/v4/zones/$CF_ZONE_ID/dns_records" > /dev/null
    fi
    echo "[create] dns ok"

    echo "[create] fetching connector token"
    local connector_token
    connector_token="$(cf_api "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel/$tunnel_id/token" \
        | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['result']) if d['success'] else sys.exit(f'error: {d[\"errors\"]}')")"

    echo "[create] stopping any quick tunnel on $HOST"
    ssh -o BatchMode=yes "$HOST" "pkill -f 'cloudflared tunnel --url' 2>/dev/null; true"

    echo "[create] installing cloudflared service on $HOST"
    ssh -o BatchMode=yes "$HOST" "cloudflared service uninstall 2>/dev/null; cloudflared service install $connector_token"
    ssh -o BatchMode=yes "$HOST" "systemctl is-active cloudflared"
}

cmd_status() {
    local tunnel_id
    tunnel_id="$(tunnel_id_by_name)"
    echo "tunnel: $TUNNEL_NAME id=${tunnel_id:-<missing>}"
    if [[ -n "$tunnel_id" ]]; then
        cf_api "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel/$tunnel_id" \
            | python3 -c "import json,sys; d=json.load(sys.stdin)['result']; print('status:', d['status'], 'conns_active_at:', d.get('conns_active_at'))"
    fi
    echo "dns:"
    cf_api "https://api.cloudflare.com/client/v4/zones/$CF_ZONE_ID/dns_records?name=$CF_HOSTNAME" \
        | python3 -c "import json,sys; [print('  ', r['type'], r['name'], '->', r['content'], 'proxied' if r['proxied'] else 'dns-only') for r in json.load(sys.stdin)['result']]"
    echo "remote service:"
    ssh -o BatchMode=yes "$HOST" "systemctl is-active cloudflared || true"
}

cmd_destroy() {
    local tunnel_id
    tunnel_id="$(tunnel_id_by_name)"
    if [[ -z "$tunnel_id" ]]; then
        echo "[destroy] no tunnel $TUNNEL_NAME found"
    else
        echo "[destroy] uninstall remote service"
        ssh -o BatchMode=yes "$HOST" "cloudflared service uninstall 2>&1 | tail -3 || true"
        echo "[destroy] delete tunnel $tunnel_id"
        cf_api -X DELETE "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/cfd_tunnel/$tunnel_id" > /dev/null
    fi
    echo "[destroy] DNS untouched (use Cloudflare dashboard to remove $CF_HOSTNAME CNAME if desired)"
}

case "${1:-}" in
    create) cmd_create ;;
    status) cmd_status ;;
    destroy) cmd_destroy ;;
    *) echo "usage: $0 {create|status|destroy}" >&2; exit 2 ;;
esac
