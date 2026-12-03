# WhaleChan 部署规范

把开发分支的改动更新到现有云端实例，并确认服务真的可用。文中的路径相对仓库根目录；
云端地址、账号与私钥一律来自环境变量，不写死在仓库文件里。

## 1. 触发与适用

- 触发词：「部署」「上线」「重新部署」「发布到服务器」。
- 适用：现有实例的例行更新（后端代码、前端页面、插件、配置模板）。
- 不适用：对外开源发版（见 [开源发布](../open-source-release/references/guide.md)）、
  首次装机、换服务器、改数据库结构或生产配置——这些需要单独确认。

## 2. 固定顺序（硬规则）

1. **核对工作区**：`git status --short`。按主题分组提交，一次提交只做一件事。
2. **测试**：后端 pytest；前端 `pnpm ts:check` 与 `pnpm build:prod`。
3. **推送**：推到 `origin` 的当前开发分支，并校验远端哈希等于本地 `HEAD`。
4. **部署**：走项目内部署脚本（第 4 节），或经确认的定向部署。
5. **验证**：按第 6 节清单逐项确认。
6. **回报**：提交哈希、部署目录、验证结果、未做的部分（第 7 节）。

- 推送失败（网络、权限、非快进）一律停下修好再部署，**不允许本地改完直接上线**。
- 不为部署而 force push 共享分支；公开仓库的历史规则见开源发布技能。
- 部署失败时保留已推送的提交，在回报里写清回滚点。

```powershell
git add -A
git status --short                       # 确认没有构建产物、本地配置混进来
git commit -m "<一句话说明改动>"
git push origin HEAD:refs/heads/<当前分支>
git ls-remote origin refs/heads/<当前分支>   # 哈希必须与本地 git rev-parse HEAD 一致
```

## 3. 推送范围

| 仓库 / 目标 | 何时推送 |
| --- | --- |
| `origin`（内部开发仓库，默认远端） | **每次部署必推**当前开发分支；`main` 不在本流程内改动 |
| 公开仓库 `whalechan-qqbot-open`（Gitee / GitHub） | 仅当用户要求「发布开源 / 同步公开仓库」时，按开源发布流程推 |
| Releases 发行资产 | 仅正式发版时产生，部署不触发 |

- 推送前确认没有带入：`frontend/web/dist/`、`deploy/upload/`、`backend/env/.env.*`、
  `docker/.env`、日志与数据库文件。
- 推送后建议核对远端文件清单（新文件是否真的进去了），避免只在本地存在。

## 4. 部署方式

现有云端是「原生 Python + Docker（MySQL / Redis）」，由项目根 `更新部署.py` 驱动，
服务器端助手是 `deploy/server/update_native.py`。

| 环境变量 | 说明 |
| --- | --- |
| `FA_HOST` | 服务器地址，必填 |
| `FA_USER` / `FA_SSH_PORT` | 登录用户（默认 `root`）/ 端口（默认 22） |
| `FA_KEY` | 部署私钥路径（默认 `deploy/fa_deploy`，不入库） |
| `FA_REMOTE_DIR` | 云端项目目录（默认 `/root/Whale-Chan-QQbot`） |
| `FA_PUBLIC_URL` | 后台访问根地址，用于前端构建注入 |

```powershell
$env:FA_HOST = '<服务器地址>'
$env:FA_PUBLIC_URL = 'http://<服务器地址>:8001'
.\backend\.venv\Scripts\python.exe 更新部署.py --check   # 首次或换机：只做云端预检
.\backend\.venv\Scripts\python.exe 更新部署.py --all     # 前后端一起更新
```

- 只改后端用 `--backend-only`，只改前端用 `--frontend-only`。
- 脚本自带：备份、增量清单、停服替换、健康检查、失败回滚，并保留最近一次回滚快照。
- 改动集中且边界清楚时可以做**定向部署**（只替换目标文件），但必须：
  逐文件比对云端现状 → 保留云端已有生产差异 → 独立校验 → 健康检查失败立即恢复。
- 部署脚本自身有改动时，先提交脚本，再部署，否则别人无法复现。

## 5. 前端构建注意

```powershell
cd frontend/web
pnpm ts:check
pnpm build:prod
```

- 受限环境（沙箱、只读临时目录）下 esbuild 收尾删除临时文件会失败，
  报 `[vite:esbuild-transpile] remove ...: Access is denied`；把临时目录指到工作区再构建：
  ```powershell
  $scratch = Join-Path (Resolve-Path ../../.git).Path 'vite-build-tmp'
  New-Item -ItemType Directory -Path $scratch -Force | Out-Null
  $env:TEMP = $scratch
  $env:TMP = $scratch
  ```
- 构建后确认 `frontend/web/dist/index.html` 是本次产物（内容/哈希与上次不同）。

## 6. 验证清单

- **单一进程**：`pgrep -af 'main.py run --env=prod'` 只应有一条；核对启动时间与本次部署一致。
- **健康检查**：`/api/v1/monitor/health/check` 的 `db_status`、`redis_status` 均为 `1`。
- **公网可达**：首页与本次改动的页面/接口返回 200；静态资源哈希与本地构建一致。
- **日志干净**：本次启动无异常堆栈；NapCat 重连成功（日志出现 `消息 WebSocket 已连接`）。
- **定时任务类改动**：调度器已启动，新任务在日志或后台任务页可见，执行时间符合预期。
- **功能冒烟**：按本次改动定制（如表情收藏、日志清理、工具调用）。
- 只读验证优先：能在只读方式下确认的，不要额外产生业务数据。

## 7. 回报格式

1. 推送：分支名 + 提交哈希列表 + `ls-remote` 校验结果。
2. 部署：部署目录/备份路径、发布文件数、包大小或耗时。
3. 验证：逐条列出已通过项，**并单独写出未验证项**（例如「未在真实 QQ 群点过」）。
4. 风险与后续：需要用户手工确认的开关、需要重启才生效的配置、建议下一步。

## 8. 常见坑

1. **云端有生产差异**（`ALLOWED_HOSTS`、连接串、插件目录）：整包覆盖会抹掉，定向部署前逐文件比对。
2. **前端构建收尾失败**：临时目录不可写，不是代码问题（见第 5 节）。
3. **旧进程残留**：端口占用或双实例，务必用 `pgrep` 确认只有一条并核对启动时间。
4. **提交混入产物**：`git add -A` 前先看 `git status`，构建产物与本地配置不应入库。
5. **只推了部分改动**：新文件忘加、或推送后才发现漏文件；推送后核对远端文件列表。
6. **没带 `ENVIRONMENT=prod`**：在云端手工执行命令时漏了环境变量，会读到 dev 配置。
7. **部署后没有验证就说成功**：健康检查通过不等于功能可用，冒烟项要按改动定制。

## 9. 授权边界

- 部署＝重启生产、影响线上用户，必须由用户明确要求触发。
- 用户的「部署」授权包含：提交并推送代码、更新云端、重启服务、只读验证。
- 不包含：对外发布开源资产、修改生产配置或数据库、迁移/扩容机器；这些需要单独确认。
- `.agents/skills/` 会随开源快照公开：本文件与其它入库文件**不得写入公网 IP、域名、
  账号口令或私钥的真实值**，一律用环境变量占位；需要记录环境细节时写在
  `.gitignore` 覆盖的本地文件里。
