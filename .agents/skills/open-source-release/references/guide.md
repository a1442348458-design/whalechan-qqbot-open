# WhaleChan 开源发布规范

面向「把当前版本对外发布」：源码进公开仓库，部署包进下载页。文中的路径相对仓库根目录；
命令按 Windows PowerShell 与 bash 各自的习惯给出，另一套环境自行替换。

## 1. 发布物与仓库

| 发布物 | 位置 | 内容 |
| --- | --- | --- |
| 源码（国内） | `https://gitee.com/asdnasda/whalechan-qqbot-open` | 完整源码 + 部署配置，`main` 单线 |
| 源码（海外） | `https://github.com/a1442348458-design/whalechan-qqbot-open` | 与 Gitee 同一提交，开启 Use this template |
| 部署 ZIP | Releases 资产 `whalechan-<版本>.zip` | 部署脚本、Compose、配置模板、指南 |
| 离线镜像包 | Releases 资产 `whalechan-images-<版本>.tar.gz` | backend、web、redis 三个镜像 |
| 校验文件 | 与上面两个资产同名的 `.sha256` | `sha256 文件名`，供 `sha256sum -c` 使用 |

- 发行资产统一放 `https://github.com/a1442348458-design/whalechan-releases/releases`，
  **源码仓库不放二进制**（Gitee 单文件上限 100MB；`.gitignore` 里 `deploy/upload/` 就是这个原因）。
- 文档里的下载入口只写这个 Releases 页面，不写具体文件直链，换版本时无需改链接。
- Netlify 反代是独立仓库 `whalechan-netlify-proxy`，只随反代自身变更发布，不随主版本走。

## 2. 发版前检查

1. **版本号**：语义化版本（如 `3.0.0-rc.4`），全仓库同一口径；镜像 tag 必须等于版本号，
   `package_release.py` 会拒绝 `:3.0.0-rc.3` 这类与版本不一致的 tag。
2. **变更清单**：`git log --oneline <上个版本>..HEAD`，逐条确认是否值得写进发行说明。
3. **测试**：
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m pytest -q tests
   ```
   ```powershell
   cd frontend/web
   pnpm ts:check      # vue-tsc --noEmit --skipLibCheck
   pnpm build:prod    # vite build --mode production
   ```
4. **敏感信息扫描**：对将公开的文件逐个匹配，命中即为阻断项。
   - 私钥头 `-----BEGIN ... PRIVATE KEY-----`
   - 云厂商 Key（`AKIA…`）、Google `AIza…`、OpenAI `sk-…`、GitHub `gh[pousr]_…`、Slack `xox…`
   - JWT（`eyJ….….…`）
   - 生产域名、服务器公网 IP、内网网段、ICP 备案号
   - 确认 `docker/.env`、`backend/env/.env.*`、`deploy/fa_deploy*`、`deploy/known_hosts`
     仍是未跟踪状态（这些在 `.gitignore` 里，但换机器或 force-add 会破防）。
5. **环境专属内容**：私人运维手册（生产域名、服务器目录、种子口令文件）、
   硬编码服务器 IP 的发布脚本、上游模板自带的文档站，都不进公开快照。

## 3. 源码同步到两个公开仓库

公开仓库是**独立历史的干净快照**，不是开发仓库的镜像；两条线各自推进，靠补丁同步。

### 3.1 生成快照

```bash
git clone --single-branch --branch <开发分支> <本地开发仓库路径> ../whalechan-oss-snapshot
cd ../whalechan-oss-snapshot
rm -rf .git          # 丢弃开发历史
git init -b main
git add -A
git commit -m "WhaleChan QQ Bot 开源模板初始提交"
```

- **不要用 `git archive` + `tar` 导出**：Windows 上 tar 会按本地代码页解释 UTF-8 文件名，
  `更新部署.py`、`黑底logo透明.svg` 会变成 `鏇存柊閮ㄧ讲.py` 之类的乱码，源码里的引用随之失效。
- 克隆出来的工作区已排除被忽略的文件，正好等于「应该公开的部分」。
- 需要删的公开前内容在第 2.5 条，删除后要顺带修 `README`、`CONTRIBUTING` 里指向它的链接。

### 3.2 脱敏（历史实践，按项目现状复核）

| 位置 | 处理 |
| --- | --- |
| 私人运维手册（如 `DEPLOYMENT.md`） | 删除；运维信息留在内部仓库 |
| 硬编码服务器 IP 的发布脚本（如 `deploy-artifacts.sh`） | 删除 |
| 上游模板文档站（如 `frontend/docs/`） | 删除；该目录本就在 `.gitignore` 里 |
| `backend/app/config/setting.py` 的 `ALLOWED_HOSTS` / `OAUTH_ALLOWED_HOSTS` | 改为中性默认值，并同步 `backend/tests/test_security_defaults.py` 的断言 |
| `docker/docker-compose.yaml` 的 Host 校验默认值 | 与代码默认值保持一致（可用 `'[]'` + 本机回环） |
| 种子数据 `backend/sql/sys_param.json`、`sys_user.json` | 清掉生产域名、头像/Logo 绝对地址、备案号、帮助文档链接 |
| 前端常量 `definitions.ts`、`fa-logo`、`brand-avatar`、控制台横幅 | 指向本项目仓库或改为中性值 |
| `CONTRIBUTING.md` | 重写为双平台入口，删掉上游 Issue 链接与社区二维码 |

### 3.3 推送与校验

```bash
git remote add gitee  git@gitee.com:asdnasda/whalechan-qqbot-open.git
git remote add github git@github.com:a1442348458-design/whalechan-qqbot-open.git
git push gitee  HEAD:refs/heads/main
git push github HEAD:refs/heads/main
git ls-remote gitee  refs/heads/main
git ls-remote github refs/heads/main      # 两边必须同一个提交哈希
```

- 首次发布才允许 `--force`；公开仓库已有历史时，日常同步用补丁：
  `git format-patch -1 --stdout <commit>` 后在公开仓库 `git am`，并逐文件比对内容一致。
- GitHub 仓库还要单独勾选 **Settings → Template repository**，推送本身不会打开这个开关；
  Gitee 个人仓库一般没有模板开关，README 给 Fork 入口即可。
- 公开仓库的 `main` 与开发仓库的 `main` 无关，**不要**用开发分支覆盖公开历史。

## 4. 构建镜像与部署 ZIP

### 4.1 前端发布构建

```powershell
cd frontend/web
$env:VITE_APP_WS_ENDPOINT='wss://<你的域名>'
pnpm build:prod
```

受限环境（沙箱、只读临时目录）下 esbuild 会在收尾时删除临时文件失败，
报 `[vite:esbuild-transpile] remove ...: Access is denied`；把临时目录指到工作区内再构建：

```powershell
$scratch = Join-Path (Resolve-Path ../../.git).Path 'vite-build-tmp'
New-Item -ItemType Directory -Path $scratch -Force | Out-Null
$env:TEMP = $scratch
$env:TMP = $scratch
```

### 4.2 镜像

```bash
docker build --platform linux/amd64 -f docker/release/backend.Dockerfile -t whalechan-backend:<版本> .
docker build --platform linux/amd64 -f docker/release/web.Dockerfile   -t whalechan-web:<版本> .
docker pull  --platform linux/amd64 redis:7-alpine
docker save -o whalechan-images-<版本>.tar whalechan-backend:<版本> whalechan-web:<版本> redis:7-alpine
gzip -9 whalechan-images-<版本>.tar
sha256sum whalechan-images-<版本>.tar.gz > whalechan-images-<版本>.tar.gz.sha256
```

镜像 tag 必须与版本号一致；Redis 用 `redis:7-alpine` 固定上游版本。

### 4.3 部署 ZIP

```bash
python docker/release/package_release.py --version <版本>
# 使用镜像仓库时追加（两个参数必须同时给，且 tag 等于版本号）：
#   --backend-image <registry>/whalechan-backend:<版本> --web-image <registry>/whalechan-web:<版本>
```

产物：`docker/release/dist/whalechan-<版本>.zip` 与 `.zip.sha256`。

- 打包内容固定为 `.env.example`、`ACCEPTANCE.md`、`README.md`、`compose.yaml`、
  `compose.ops.yaml`、`compose.plugins.yaml`、`maintenance.py`、`start.cmd`、`start.ps1`、`start.sh`。
- ZIP 内统一前缀 `whalechan-<版本>/`；`start.sh` 权限 `0755`，`start.cmd` 转 CRLF，其余统一 LF。
- 脚本会把 `WHALECHAN_BACKEND_IMAGE` / `WHALECHAN_WEB_IMAGE` 写进包内 `.env.example`；
  本地标签版由维护者另外导镜像包，两者要配对发布。

## 5. 上传 Releases

1. 新建 Release，tag 用 `v<版本>`（或与源码仓库标签同名），标题写产品名 + 版本。
2. 上传四个资产：`whalechan-<版本>.zip`、`.zip.sha256`、`whalechan-images-<版本>.tar.gz`、`.tar.gz.sha256`。
3. 发行说明写清：版本与日期、变更要点、两种安装命令、校验方式、已知问题、升级与回滚提示。
   安装命令直接从 `docker/release/README.md` 抄，保证与包内文件一致：

   ```bash
   docker load -i whalechan-images-<版本>.tar.gz
   unzip whalechan-<版本>.zip
   cd whalechan-<版本>
   bash start.sh
   ```

4. 预发布版本勾选 pre-release，避免用户把 rc 当成稳定版。
5. 上传后回填文档：`docker/release/README.md` 里的版本号与文件名示例、根 `README.md` 的下载入口。

## 6. 发布后验证

- **资产完整性**：下载后 `sha256sum -c whalechan-<版本>.zip.sha256`；Windows 用
  `Get-FileHash -Algorithm SHA256` 比对。ZIP 解压后应只有 `whalechan-<版本>/` 一个目录。
- **冒烟部署**：全新目录解压 → `docker load` 导入镜像 → `bash start.sh`（或双击 `start.cmd`）
  → 打开 `http://127.0.0.1:8080` 登录 → `/api/v1/monitor/health/check` 的
  `db_status`、`redis_status` 均为 1。
- **连接链路**：配好 NapCat 后私聊机器人发 `#帮助`，确认能收到回复。
- **文档一致性**：两个公开仓库 `git ls-remote` 的 `main` 与本次发布提交一致；
  README 的下载链接可点开，`docker/release/README.md` 里的文件名与资产实际名称逐字相同。
- **`ACCEPTANCE.md` 是正式发布门槛**：Windows 与 Linux 两个平台各跑一遍清单，
  记录系统、Docker/Compose 版本、ZIP 的 SHA-256 与镜像 tag；未完成时不要对外称「正式版」。

## 7. 文档同步清单

- `docker/release/README.md`：下载文件名、版本示例、安装命令。
- 根 `README.md` / `README.en.md`：下载入口、两个源码仓库地址、模板用法。
- `CHANGELOG.md`：新增版本段落（Keep a Changelog 风格，日期 + 分类）。
- `THIRD_PARTY_NOTICES.md`：新增第三方素材或上游代码时补登记。

## 8. 回滚

- **源码**：公开仓库用 `git revert` 提交回退，不删除历史；确需撤回错误发布时先确认是否首次发布。
- **发行资产**：把 Release 标记为 pre-release 或补充「已知问题 + 替代版本」，必要时下架资产，
  但保留说明文字，避免已下载用户找不到上下文。
- **部署包**：引导用户用上一版本 ZIP 与镜像包，并按部署指南的「升级与回退」用升级前快照恢复数据。

## 9. 常见坑

1. **文件名乱码**：`git archive` + `tar` 在 Windows 会把 UTF-8 文件名解坏（见 3.1），一律用 clone。
2. **前端构建收尾失败**：esbuild 临时目录不可写（见 4.1），把 `TEMP`/`TMP` 指到工作区。
3. **版本与镜像 tag 不一致**：`package_release.py` 直接报错退出，先统一版本再打包。
4. **公开快照带生产差异**：`ALLOWED_HOSTS` 通配、种子数据里的生产域名与备案号最容易被带出去。
5. **误覆盖公开历史**：公开仓库与开发仓库是两条历史，日常同步用补丁，不要强推。
6. **模板开关没打开**：GitHub 需要手动勾选 Template repository，否则「Use this template」不出现。
7. **把安装包塞进源码仓库**：Gitee 100MB 限制，且会把仓库撑大；资产只进 Releases。
8. **发布 ≠ 部署**：云端生产部署走 `deploy/` 里的脚本，属于另一项授权，
   发布开源包不需要、也不代表获得部署或重启生产的许可。

## 10. 一次发布的快速清单

- [ ] 版本号确定，镜像 tag 与之一致
- [ ] 后端测试、前端类型检查与构建通过
- [ ] 敏感信息扫描无命中，未跟踪文件仍是未跟踪
- [ ] 快照由 clone 生成，脱敏项已复核
- [ ] Gitee / GitHub 推送到同一提交，`git ls-remote` 校验通过
- [ ] GitHub 模板开关已勾选
- [ ] 镜像包、ZIP、两个 `.sha256` 已生成并本地校验
- [ ] Release 说明含变更、安装、校验、回滚
- [ ] README 与部署指南的版本与文件名已同步
- [ ] 冒烟部署通过（后台可登录、健康检查正常、`#帮助` 有回复）
- [ ] `ACCEPTANCE.md` 两平台验收结果已记录
