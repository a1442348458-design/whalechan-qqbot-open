"""部署后直连检查（明确忽略本机环境代理）；仅使用 Python 标准库。"""
import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument("base_url", help="例如 https://your-site.netlify.app")
args = parser.parse_args()
base = args.base_url.rstrip("/")
if urllib.parse.urlsplit(base).scheme != "https":
    parser.error("请使用 https 部署地址")
key = os.environ.get("PIXIV_PROXY_KEY", "")
if not key:
    parser.error("请先设置环境变量 PIXIV_PROXY_KEY，与 Netlify 的 PROXY_KEY 一致")

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def check(path, headers=None):
    request = urllib.request.Request(base + path, headers={"x-proxy-key": key, **(headers or {})})
    try:
        response = opener.open(request, timeout=35)
    except urllib.error.HTTPError as error:
        response = error
    except (urllib.error.URLError, TimeoutError) as error:
        print(path, "连接失败：", type(error).__name__)
        return
    with response:
        data = response.read(1_000_000)
        print(path, "HTTP", response.code, response.headers.get("content-type", ""))
        try:
            value = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            print("返回非 JSON，可能是平台错误页或验证页面")
            return
        if path == "/health":
            print(value)
        elif isinstance(value.get("illusts"), list):
            print("搜索成功，作品数量：", len(value["illusts"]))
        elif "error" in value:
            print("收到 Pixiv error 字段；未授权时属于预期响应，尚不代表登录搜图成功")
        else:
            print("JSON 字段：", list(value)[:8])


print("本次测试不使用 HTTP_PROXY/HTTPS_PROXY 环境代理")
check("/health")
token = os.environ.get("PIXIV_ACCESS_TOKEN", "")
check("/api/v1/search/illust?word=landscape&search_target=partial_match_for_tags&sort=date_desc",
      {"authorization": "Bearer " + token} if token else {})
if not token:
    print("未设置 PIXIV_ACCESS_TOKEN，只检查未登录的 API 响应；完整搜图仍需有效 Pixiv 凭证。")
