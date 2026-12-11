# WhaleChan QQ Bot

[简体中文](README.md)

WhaleChan is a self-hosted QQ bot with a web admin console. It supports command plugins, AI chat, group administration, and scheduled subscriptions. The backend uses FastAPI and the admin console uses Vue 3.

## Get started

| Option | Entry point |
| --- | --- |
| Install a release (recommended) | Download the deployment ZIP, offline image archive, and SHA-256 checksums from the [GitHub Releases page](https://github.com/a1442348458-design/whalechan-releases/releases), then follow the [Docker deployment guide](docker/release/README.md). |
| Start from this repository | Use **Use this template** on GitHub, or fork the repository on Gitee. |
| Develop from source | Clone the repository and follow "Run locally" below. |

Sources are mirrored on [Gitee](https://gitee.com/asdnasda/whalechan-qqbot-open) and [GitHub](https://github.com/a1442348458-design/whalechan-qqbot-open) with the same code and version tags. Release archives and checksums stay on the download page above.

See [Docker release deployment](docker/release/README.md) for building the images, starting the stack, and mounting your plugins.

## Run locally

You need Python 3.12, uv, Node.js 20.19 or newer, pnpm 9.15.3, and Redis. The quick start uses SQLite. MySQL and PostgreSQL are also supported. Start from the cloned repository root.

1. Start a local Redis instance, or enter the connection settings for an existing instance in the next step. With Docker, run:

   ```sh
   docker run --rm -p 127.0.0.1:6379:6379 redis:7-alpine
   ```

2. Configure the backend in a new terminal. The command generates two random values. Put them in `SECRET_KEY` and `INITIAL_ADMIN_PASSWORD`, respectively. In PowerShell, you can use `Copy-Item` in place of `cp`.

   ```sh
   cd backend
   cp env/.env.example env/.env.dev
   uv run --no-project --python 3.12 python -c "import secrets; print(secrets.token_hex(32)); print('Whale-' + secrets.token_urlsafe(20))"
   ```

   Save `env/.env.dev` and start the backend. The first run initializes the database and the administrator account.

   ```sh
   uv sync --locked --extra sqlite
   uv run --no-sync main.py run --env=dev
   ```

3. In another terminal, start the admin console from the repository root.

   ```sh
   cd frontend/web
   pnpm install --frozen-lockfile
   pnpm dev
   ```

4. Open `http://127.0.0.1:5180` and sign in as `admin` using `INITIAL_ADMIN_PASSWORD`. This setting is used only when the user table is initialized. Change the password in the console after setup. The backend listens on `127.0.0.1:8001` by default. Use `frontend/web/.env.development.local` to override the frontend's local backend address.

## Connect QQ

Choose one transport. Edit `backend/env/.env.dev` and restart the backend.

- **OneBot 11 (NapCat / SnowLuma).** Enable the protocol server's forward WebSocket. Set `QQBOT_ENABLED=true`, `MESSAGE_TRANSPORT=onebot`, and `MESSAGE_WS_ENABLED=true` in the backend, then fill in `MESSAGE_WS_URL` and the matching `MESSAGE_WS_ACCESS_TOKEN`. For SnowLuma, select the Universal role and array message format. [SnowLuma setup](backend/README.md#接入-snowluma)
- **Official QQ Bot.** Set `QQBOT_ENABLED=true` and `MESSAGE_TRANSPORT=qq_official`, enter the AppID and AppSecret, and configure a public HTTPS callback. This transport supports replies to direct messages and group mentions. Scheduled outbound messages, group history queries, and merged forwards use NapCat. [Official QQ setup in the backend guide](backend/README.md#接入-qq-官方机器人)

Once connected, send `#帮助` in a direct message or mention the bot with `#帮助` in a group. Configure a model provider if you want AI chat. The sample configuration disables automatic QQ connections, message storage, and message logs. Before enabling message collection or external AI features, review how your deployment handles chat messages and attachments. Store API keys, bot tokens, and private connection settings on the backend. `VITE_*` settings are included in the browser build.

## Development and deployment

- See the [backend guide](backend/README.md) for database and model configuration.
- See the [plugin guide](backend/qq_plugins/README.md) for plugin interfaces and examples.
- Before building for production, copy `frontend/web/.env.production.example` to `frontend/web/.env.production`, set your HTTPS and WSS URLs, and run `pnpm build:prod`. Serve the console and `/api/v1` from the same site or route them through your reverse proxy. [Docker configuration](docker/.env.example)

## Licensing

The upstream FastapiAdmin MIT copyright notice is in [LICENSE](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the sources and review status of third-party prompts, fonts, artwork, and data.
