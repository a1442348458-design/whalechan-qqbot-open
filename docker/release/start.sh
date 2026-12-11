#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
    echo "Docker Engine and Docker Compose v2 are required." >&2
    exit 1
fi
if [[ "$(docker info --format '{{.OSType}}')" != linux ]]; then
    echo "Start a Docker engine that runs Linux containers, then rerun this script." >&2
    exit 1
fi

compose=(docker compose --env-file .env -f compose.yaml)
created=false
if [[ ! -e .env ]]; then
    random_hex() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
    declare -A setup
    set_optional() {
        local key=$1 value=$2
        if [[ "$value" == *"'"* || "$value" == *'\'* || "$value" == *$'\r'* ]]; then
            echo "Use .env directly for $key values containing an apostrophe, backslash, or newline." >&2
            exit 1
        fi
        if [[ -n "$value" ]]; then setup[$key]="'$value'"; fi
    }

    ws_pattern='^wss?://[^[:space:]/?#@]+(/[^[:space:]?#]*)?$'
    ws_url=${MESSAGE_WS_URL:-}
    ws_token=${MESSAGE_WS_ACCESS_TOKEN:-}
    if [[ -t 0 && "${WHALECHAN_NONINTERACTIVE:-}" != 1 ]]; then
        while [[ ! "$ws_url" =~ $ws_pattern ]]; do
            if ! read -r -p 'OneBot forward WebSocket URL (NapCat or SnowLuma, e.g. ws://napcat-host:3001): ' ws_url; then
                echo 'OneBot WebSocket URL is required.' >&2
                exit 1
            fi
            if [[ ! "$ws_url" =~ $ws_pattern ]]; then
                echo 'Enter a ws:// or wss:// URL with a host, without credentials or a query string.' >&2
            fi
        done
        if [[ -z "$ws_token" ]]; then
            read -r -s -p 'OneBot WebSocket access token (Enter if unset): ' ws_token || ws_token=
            printf '\n'
        fi
        read -r -p 'Configure optional settings now? [y/N] ' configure || configure=
        if [[ "$configure" == [yY] ]]; then
            read -r -p 'Owner QQ (Enter to skip): ' owner || owner=
            if [[ -n "$owner" && ! "$owner" =~ ^[1-9][0-9]{0,14}$ ]]; then
                echo 'Owner QQ must be a positive number with up to 15 digits.' >&2
                exit 1
            fi
            set_optional QQBOT_OWNER_QQ "$owner"
            read -r -p 'Web port (Enter to keep the default): ' port || port=
            if [[ -n "$port" ]] && { [[ ! "$port" =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); }; then
                echo 'Web port must be between 1 and 65535.' >&2
                exit 1
            fi
            set_optional WHALECHAN_PORT "$port"

            read -r -s -p 'AI API token (Enter to skip): ' api_token || api_token=
            printf '\n'
            if [[ -n "$api_token" ]]; then
                read -r -p 'AI protocol [1=OpenAI-compatible, 2=Gemini, Enter=1]: ' provider || provider=
                case "$provider" in
                    ''|1) provider=openai; model_url= ;;
                    2) provider=google_genai; model_url=https://legendary-twilight-b5a896.netlify.app ;;
                    *) echo 'Select AI protocol 1 or 2.' >&2; exit 1 ;;
                esac
                read -r -p 'AI model name (Enter to configure later): ' model || model=
                read -r -p "AI base URL (Enter for ${model_url:-provider default}): " api_url || api_url=
                if [[ -n "$api_url" && ! "$api_url" =~ ^https?://[^[:space:]/?#@]+(/[^[:space:]?#]*)?$ ]]; then
                    echo 'Use an HTTP(S) base URL without credentials or query parameters.' >&2
                    exit 1
                fi
                set_optional OPENAI_API_KEY "$api_token"
                set_optional QQBOT_AI_PROVIDER "$provider"
                set_optional OPENAI_MODEL "$model"
                set_optional OPENAI_BASE_URL "${api_url:-$model_url}"
            fi
        fi
    fi
    if [[ ! "$ws_url" =~ $ws_pattern ]]; then
        echo 'Set MESSAGE_WS_URL to a valid OneBot ws:// or wss:// address before unattended first deployment.' >&2
        exit 1
    fi
    set_optional MESSAGE_WS_URL "$ws_url"
    set_optional MESSAGE_WS_ACCESS_TOKEN "$ws_token"
    setup[QQBOT_ENABLED]=true
    setup[MESSAGE_WS_ENABLED]=true

    umask 077
    pending=$(mktemp .env.tmp.XXXXXX)
    trap 'rm -f -- "$pending"' EXIT
    signing_key=$(random_hex)
    admin_password="Whale-$(random_hex)"
    redis_password=$(random_hex)
    setup[SECRET_KEY]=$signing_key
    setup[INITIAL_ADMIN_PASSWORD]=$admin_password
    setup[REDIS_PASSWORD]=$redis_password
    while IFS= read -r line || [[ -n "$line" ]]; do
        line=${line%$'\r'}
        if [[ "$line" =~ ^([A-Z_][A-Z_0-9]*)= && -n "${setup[${BASH_REMATCH[1]}]:-}" ]]; then
            key=${BASH_REMATCH[1]}
            line="$key=${setup[$key]}"
        fi
        printf '%s\n' "$line"
    done < .env.example > "$pending"
    if ln -- "$pending" .env 2>/dev/null; then
        created=true
    elif [[ ! -f .env ]]; then
        echo "Could not create .env." >&2
        exit 1
    fi
fi

images=$("${compose[@]}" config --images)
if grep -Fxq 'whalechan-backend:local' <<< "$images" && grep -Fxq 'whalechan-web:local' <<< "$images"; then
    for image in whalechan-backend:local whalechan-web:local; do
        if ! docker image inspect "$image" >/dev/null 2>&1; then
            if [[ ! -f compose.build.yaml || ! -f ../../backend/pyproject.toml ]]; then
                echo "Local images are missing. Set the released image references in .env or run this from the source repository." >&2
                exit 1
            fi
            echo "Building WhaleChan images from this source checkout..."
            "${compose[@]}" -f compose.build.yaml build
            break
        fi
    done
fi

echo "Checking required images..."
"${compose[@]}" pull --policy missing
echo "Starting WhaleChan..."
if ! "${compose[@]}" up -d --no-build --wait --wait-timeout 180; then
    "${compose[@]}" ps
    echo "Check Docker's error above. If the port is occupied, change WHALECHAN_PORT in .env." >&2
    echo "For container logs, run: docker compose logs --tail 80" >&2
    exit 1
fi

address=$("${compose[@]}" port web 80)
echo "WhaleChan is ready at http://$address"
echo "Username: admin"
if [[ "$created" == true ]]; then
    echo "Initial password: $admin_password"
else
    echo "Use your current administrator password. The first-run value is in .env."
fi
