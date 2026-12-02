# Gemini 与 Pixiv 单项目部署

同一个 Netlify 地址提供两个入口。Gemini 客户端使用站点根地址作为基础 URL，并提供自己的 Google API Key。Pixiv 客户端把同一个站点地址填入 `proxy_url`，继续使用 `/api/v1/*`、`/api/v2/*`、`/auth/token` 和 `/image/*`。用户在自己的客户端管理 Pixiv OAuth 凭据。

## 一键部署到 Netlify

[![Deploy to Netlify](https://www.netlify.com/img/deploy/button.svg)](https://app.netlify.com/start/deploy?repository=https://github.com/a1442348458-design/whalechan-netlify-proxy)

1. 点击按钮，登录 Netlify 并连接自己的 GitHub 账号，选择要部署到的团队。
2. 为 `PROXY_KEY` 填入自己生成的随机字符串并妥善保存。它专门用于 Pixiv 请求。只使用 Gemini 时也可以生成一个随机值留作备用。
3. 部署完成后复制站点根地址，例如 `https://你的站点.netlify.app`。打开地址确认站点可访问，打开 `/health` 确认 `configured` 为 `true`。这个检查只确认 Pixiv 代理读到了密钥。
4. 在 WhaleChan 配置 Gemini 时用站点根地址和自己的 Google API Key。配置 Pixiv 时用同一个站点根地址以及第 2 步的密钥，并提供自己的 Pixiv OAuth 凭据。具体位置见 [WhaleChan 部署指南](https://gitee.com/asdnasda/whale-chan-qqbot/blob/codex/open-source-prep/docker/release/README.md)。

按钮参考 [palm-netlify-proxy 的部署方式](https://github.com/antergone/palm-netlify-proxy#deploy-with-netlify)。如果部署表单未显示 `PROXY_KEY`，在 Netlify 的项目环境变量页面添加该变量，确保 Functions 作用域可用，并重新部署。[Netlify 部署按钮](https://docs.netlify.com/deploy/create-deploys/#deploy-to-netlify-button) · [Edge Functions 环境变量](https://docs.netlify.com/build/edge-functions/environment-variables/)

## 用 CLI 部署

1. 在本目录运行 `npm test`。可用 Netlify CLI 的 `netlify login` 登录，再用 `netlify link` 关联目标项目。
2. 在目标项目的运行时环境变量中设置 `PROXY_KEY`，用于认证 Pixiv 请求。沿用既有 Pixiv 项目时可复用其配置。Gemini 密钥由客户端随请求提供。
3. 运行 `netlify deploy --build` 创建预览。用 `/health` 确认 Pixiv 代理已读到配置，再分别验证 Pixiv API、图片下载和 Gemini 流式响应。
4. 两路验证通过后执行 `netlify deploy --build --prod`。 [Netlify Edge Functions 部署说明](https://docs.netlify.com/build/edge-functions/get-started/#deploy)

从整个 WhaleChan 仓库导入时，Netlify Base directory 设置为 `deploy/pixiv-netlify-proxy`。本项目通过 Edge Functions 处理 API 请求，发布目录为 `public`。

## 直连测试（不用本机梯子）

在本目录打开 PowerShell：

```powershell
$env:PIXIV_PROXY_KEY = '你在Netlify设置的PROXY_KEY'
python probe.py https://你的站点.netlify.app
```

脚本显式禁用环境代理。先检查健康接口，再请求 Pixiv 搜索接口。不带 Pixiv access token 时，上游返回鉴权错误是正常的，表示需要继续验证登录。若收到 HTML、502、504 或超时，不能算接通。

已有有效 Pixiv **access token** 时，可以继续测真实搜图：

```powershell
$env:PIXIV_ACCESS_TOKEN = '有效的Pixiv access_token'
python probe.py https://你的站点.netlify.app
```

`access_token` 与 `refresh_token` 不同，不能混填。请勿将它们发到公开仓库、截图或聊天中。

## 调用方式

Pixiv 转发请求需要 `X-Proxy-Key`。其中 Pixiv API 请求还需要通过 `Authorization` 提供 Pixiv access token。Gemini 请求使用客户端自己的 Google API Key。

| 本站入口 | 固定上游 | 方法 |
| --- | --- | --- |
| `/health` | 本地健康检查 | GET |
| `/api/v1/*`、`/api/v2/*` | `https://app-api.pixiv.net/v1/*`、`/v2/*` | GET |
| `/auth/token` | `https://oauth.secure.pixiv.net/auth/token` | POST |
| `/image/img-original/*` 等图片路径 | `https://i.pximg.net/img-original/*` | GET、HEAD |

例如搜索：

```python
import httpx

with httpx.Client(trust_env=False, timeout=35) as client:
    response = client.get(
        'https://你的站点.netlify.app/api/v1/search/illust',
        headers={
            'X-Proxy-Key': '你的代理密钥',
            'Authorization': 'Bearer 你的Pixiv access_token',
        },
        params={'word': 'landscape', 'search_target': 'partial_match_for_tags', 'sort': 'date_desc'},
    )
    response.raise_for_status()
    print(response.json())
```

图片：把 Pixiv 返回的 `https://i.pximg.net/后续路径` 换成 `https://你的站点.netlify.app/image/后续路径`，同样附带 `X-Proxy-Key`。代理自动补 Pixiv Referer，不把 Pixiv Authorization 传给图片服务器。响应 JSON 内的图片 URL 不会被自动改写。

认证：将 pixivpy 原来发往 `https://oauth.secure.pixiv.net/auth/token` 的完整 POST 请求转到本站 `/auth/token`，保留原有表单及 Pixiv 客户端头，再添加 `X-Proxy-Key`。本项目仅转发，不生成登录凭证、不内置或保存 refresh token，也不自动修改 pixivpy。Sor85 项目要接入还需调整认证地址、API 地址、图片下载地址及代理密钥请求头。

## 验证与限制

本地执行 `npm test`（Node.js 20+）验证路由、访问密钥、OAuth 请求体、图片字节和错误处理。测试使用模拟上游，真实网络可用性必须在部署后检查。

本机直连代理域名、Netlify 到 Pixiv、Pixiv OAuth 三个环节都需成功。平台出口被 Pixiv 拒绝、验证页面、访问额度限制都可能导致失败；绑定自定义域名只能改变客户端访问入口，不保证解决平台出口被拒绝的问题。

API 只允许读取，认证只允许 `/auth/token`；不支持任意网址转发。默认不开放浏览器跨域调用，适合机器人后端请求。图片响应流式转发，所有响应不缓存；代理不会打印凭证或请求内容。

参考：
- https://docs.netlify.com/build/edge-functions/get-started/
- https://docs.netlify.com/build/edge-functions/environment-variables/
