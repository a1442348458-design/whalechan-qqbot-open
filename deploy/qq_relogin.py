"""在本机窗口显示现有 NapCat / SnowLuma 的 QQ 登录码；不修改远端服务。"""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import select
import shlex
import socketserver
import struct
import threading
import tkinter as tk
import webbrowser
from contextlib import ExitStack
from pathlib import Path
from tkinter import simpledialog, ttk
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import paramiko
import qrcode

DEPLOY = Path(__file__).resolve().parent
LOOPBACK = "127.0.0.1"
MAX_CAPTURE = 2 * 1024 * 1024
WINDOW = re.compile(
    r'^\s*(0x[\da-f]+) "(?:QQ|QQ\s*登录)":\s*\("qq" "qq"\)\s+(\d+)x(\d+)\+',
    re.IGNORECASE | re.MULTILINE,
)


class LoginError(RuntimeError):
    """只包含可公开显示的固定诊断，不带二维码、凭据或上游响应。"""


def ssh_target(pins, host=None, port=None):
    if host:
        return host, int(port or 22)
    names = list(pins.keys())
    if len(names) != 1:
        raise LoginError("请设置 FA_HOST 指定已记录在 known_hosts 的云服务器。")
    match = re.fullmatch(r"\[(.+)\]:(\d+)", names[0])
    host, pinned_port = (match[1], int(match[2])) if match else (names[0], 22)
    return host, int(port or pinned_port)


def connect_ssh():
    known = Path(os.getenv("FA_KNOWN_HOSTS") or DEPLOY / "known_hosts")
    key = Path(os.getenv("FA_KEY") or DEPLOY / "fa_deploy")
    if not known.is_file() or not key.is_file():
        raise LoginError("找不到项目的 SSH 私钥或 known_hosts，请先配置部署 SSH。")
    host, port = ssh_target(
        paramiko.HostKeys(str(known)), os.getenv("FA_HOST"), os.getenv("FA_SSH_PORT")
    )
    client = paramiko.SSHClient()
    try:
        client.load_host_keys(str(known))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.connect(
            host,
            port=port,
            username=os.getenv("FA_USER") or "root",
            key_filename=str(key.resolve()),
            allow_agent=False,
            look_for_keys=False,
            timeout=8,
            auth_timeout=8,
            banner_timeout=8,
        )
        client.get_transport().set_keepalive(20)
        return client
    except (OSError, ValueError, paramiko.SSHException):
        client.close()
        raise LoginError(
            "SSH 连接失败，请检查部署密钥、主机指纹和服务器网络。"
        ) from None


class Relay(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            with self.server.transport.open_channel(
                "direct-tcpip",
                (LOOPBACK, self.server.remote_port),
                self.client_address,
                timeout=5,
            ) as channel:
                channel.settimeout(5)
                self.request.settimeout(5)
                peers = {self.request: channel, channel: self.request}
                while self.server.transport.is_active():
                    ready, _, _ = select.select(tuple(peers), (), (), 5)
                    for source in ready:
                        data = source.recv(65536)
                        if not data:
                            return
                        peers[source].sendall(data)
        except (EOFError, OSError, paramiko.SSHException):
            return


def forwarded_origin(stack, client, remote_port):
    # 随机本机端口避免抢占用户已打开的 noVNC 隧道。
    server = stack.enter_context(socketserver.ThreadingTCPServer((LOOPBACK, 0), Relay))
    server.transport = client.get_transport()
    server.remote_port = remote_port
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stack.callback(server.shutdown)
    return f"http://{LOOPBACK}:{server.server_address[1]}"


def is_qq_login_url(value):
    if not isinstance(value, str) or len(value) > 1024:
        return False
    try:
        parts = urlsplit(value)
        return (
            parts.scheme == "https"
            and parts.netloc == "txz.qq.com"
            and parts.path == "/p"
            and bool(parse_qs(parts.query).get("k"))
            and not parts.fragment
        )
    except ValueError:
        return False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class NapCat:
    name = "NapCat"
    browser_path = "/webui/qq_login"

    def __init__(self, origin, ask):
        self.origin = origin
        self.ask = ask
        self.credential = None
        self.opener = build_opener(ProxyHandler({}), NoRedirect)

    def api(self, path, params=None):
        headers = {"Content-Type": "application/json"}
        if self.credential:
            headers["Authorization"] = f"Bearer {self.credential}"
        request = Request(
            self.origin + "/api/" + path, json.dumps(params or {}).encode(), headers
        )
        try:
            with self.opener.open(request, timeout=6) as response:
                data = json.loads(response.read(65536))
        except (OSError, ValueError):
            raise LoginError(
                "无法读取 NapCat WebUI API，请检查端口，或使用浏览器扫码。"
            ) from None
        if (
            not isinstance(data, dict)
            or data.get("code") != 0
            or not isinstance(data.get("data"), dict)
        ):
            raise LoginError(
                "NapCat 未返回所需数据，请检查 WebUI 令牌、登录状态或直接打开控制台。"
            )
        return data["data"]

    def authenticate(self):
        token = self.ask("请输入 NapCat WebUI 令牌（不是 OneBot Token）：")
        if not token:
            raise LoginError("未输入 WebUI 令牌；也可点击「打开原登录界面」。")
        payload = {"hash": hashlib.sha256((token + ".napcat").encode()).hexdigest()}
        data = self.api("auth/login", payload)
        if data.get("require2FA"):
            code = self.ask("请输入 NapCat 的两步验证码：")
            if not code:
                raise LoginError("未完成两步验证。")
            data = self.api("auth/login", {**payload, "totpCode": code})
        credential = data.get("Credential")
        if not isinstance(credential, str) or not credential:
            raise LoginError("NapCat 没有颁发 WebUI 会话。")
        self.credential = credential

    def fetch(self):
        if not self.credential:
            self.authenticate()
        try:
            data = self.api("QQLogin/CheckLoginStatus")
        except LoginError:
            self.credential = None
            raise
        if data.get("loginPhase") in {"qrcode_scanned", "initializing"}:
            raise LoginError("手机已扫码或 QQ 正在初始化，请在手机上确认。")
        if data.get("isLogin") and not data.get("isOffline"):
            raise LoginError("NapCat 已在线，无需重新扫码。脚本不会自动退出账号。")
        value = data.get("qrcodeurl")
        if not is_qq_login_url(value):
            value = self.api("QQLogin/GetQQLoginQrcode").get("qrcode")
        return value


def login_window(tree):
    candidates = [
        xid
        for xid, w, h in WINDOW.findall(tree)
        if 280 <= int(w) <= 430 and 360 <= int(h) <= 560
    ]
    return candidates[0] if len(candidates) == 1 else None


def decode_xwd(raw):
    """只接受此部署使用的 24 位 TrueColor ZPixmap，不解析其他 XWD 变体。"""
    from PIL import Image

    if len(raw) < 100:
        raise LoginError("QQ 登录窗口图像不完整，请使用 noVNC。")
    h = struct.unpack_from("!25I", raw)
    header, version, kind, depth, width, height, offset, order = h[:8]
    bpp, stride, visual, red, green, blue, _, _, colors = h[11:20]
    pixel_offset = header + 12 * colors
    layout = {(0, 32): "BGRX", (0, 24): "BGR", (1, 24): "RGB"}.get((order, bpp))
    if (
        not layout
        or (version, kind, depth, offset, visual) != (7, 2, 24, 0, 4)
        or (red, green, blue) != (0xFF0000, 0xFF00, 0xFF)
        or not (
            280 <= width <= 430 and 360 <= height <= 560 and 100 <= header <= len(raw)
        )
        or not (width * (bpp // 8) <= stride <= width * (bpp // 8) + 4)
        or pixel_offset + stride * height != len(raw)
    ):
        raise LoginError("QQ 登录窗口图像格式不匹配，请使用 noVNC。")
    return Image.frombytes(
        "RGB", (width, height), raw[pixel_offset:], "raw", layout, stride, 1
    )


class SnowLuma:
    name = "SnowLuma"
    browser_path = "/vnc.html"

    def __init__(self, origin, client):
        self.origin = origin
        self.client = client
        directory = os.getenv("SNOWLUMA_COMPOSE_DIR") or "/opt/whalechan-snowluma"
        self.compose = f"timeout 9s docker compose --project-directory {shlex.quote(directory)} exec -T snowluma"

    def read_remote(self, command, limit):
        try:
            _, output, _ = self.client.exec_command(command, timeout=10)
            data = output.read(limit + 1)
            if len(data) <= limit and output.channel.recv_exit_status() == 0:
                return data
        except (EOFError, OSError, paramiko.SSHException):
            pass
        raise LoginError("未能从 SnowLuma 读取登录窗口，请打开 noVNC 手动扫码。")

    def fetch(self):
        try:
            import zxingcpp
        except ImportError:
            raise LoginError(
                "缺少本机二维码识别组件 zxing-cpp，请打开 noVNC，或按部署文档安装组件。"
            ) from None
        tree = self.read_remote(f"{self.compose} xwininfo -root -tree", 65536).decode(
            errors="replace"
        )
        xid = login_window(tree)
        if not xid:
            raise LoginError(
                "未找到独立的 QQ 登录窗口：可能已在线，或需要先进 noVNC 切到扫码页。"
            )
        # xid 仅来自上述十六进制匹配。只传输登录窗口，在本机内存识别，不保存截图。
        raw = self.read_remote(f"{self.compose} xwd -silent -id {xid}", MAX_CAPTURE)
        try:
            with decode_xwd(raw) as image:
                codes = zxingcpp.read_barcodes(
                    image.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode
                )
        except (OSError, ValueError):
            raise LoginError("登录图像无法读取，请使用 noVNC。") from None
        values = {code.text for code in codes if is_qq_login_url(code.text)}
        if len(values) != 1:
            raise LoginError(
                "未识别到 QQ 登录二维码，请先在 noVNC 切到扫码页或刷新过期二维码。"
            )
        return values.pop()


def show_login(window, provider):
    window.title(f"{provider.name} · QQ 扫码登录")
    frame = ttk.Frame(window, padding=20)
    frame.pack(fill="both", expand=True)
    status = tk.StringVar(value="点击「获取二维码」，用手机 QQ 扫码并确认。")
    ttk.Label(frame, textvariable=status, wraplength=400, justify="center").pack(pady=6)
    view = ttk.Label(frame, anchor="center")
    view.pack(fill="both", pady=8)
    buttons = ttk.Frame(frame)
    buttons.pack()
    expiry = None

    def clear():
        nonlocal expiry
        if expiry:
            window.after_cancel(expiry)
            expiry = None
        view.configure(image="")
        view.image = None

    def expire():
        nonlocal expiry
        expiry = None
        clear()
        status.set("已隐藏二维码；如果还没登录，请重新获取。")

    def fetch():
        nonlocal expiry
        clear()
        status.set("正在获取二维码…")
        window.update_idletasks()
        try:
            value = provider.fetch()
            if not is_qq_login_url(value):
                raise LoginError("没有可显示的 QQ 登录二维码，请打开原登录界面。")
            with io.BytesIO() as buffer:
                qrcode.make(value, box_size=8, border=4).save(buffer, format="PNG")
                view.image = tk.PhotoImage(data=base64.b64encode(buffer.getvalue()))
            view.configure(image=view.image)
            status.set("请使用手机 QQ 扫码并确认。确认后关闭窗口即可。")
            expiry = window.after(90000, expire)
        except LoginError as exc:
            status.set(str(exc))

    ttk.Button(buttons, text="获取二维码", command=fetch).pack(side="left", padx=3)
    ttk.Button(
        buttons,
        text="打开原登录界面",
        command=lambda: webbrowser.open(provider.origin + provider.browser_path),
    ).pack(
        side="left",
        padx=3,
    )
    ttk.Button(buttons, text="关闭", command=window.destroy).pack(side="left", padx=3)
    # 雪花协议端只读取现有原生登录窗口，不发送鼠标操作或让账号下线。
    if isinstance(provider, SnowLuma):
        window.after(100, fetch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", nargs="?", choices=("napcat", "snowluma"))
    parser.add_argument(
        "--local", action="store_true", help="NapCat 在当前电脑；不建立 SSH 隧道"
    )
    parser.add_argument(
        "--check", action="store_true", help="只检查 SSH 与登录页面可达性，不取二维码"
    )
    args = parser.parse_args()
    if not args.provider and args.check:
        parser.error("--check 需要指定 napcat 或 snowluma")
    if not args.provider:
        print(
            "1. SnowLuma（云服务器）\n2. NapCat（云服务器）\n3. NapCat（本机）\n0. 退出"
        )
        choice = input("请选择 [1]：").strip()
        if choice == "0":
            return 0
        if choice not in {"", "1", "2", "3"}:
            parser.error("请输入 0、1、2 或 3")
        args.provider = "napcat" if choice in {"2", "3"} else "snowluma"
        args.local = choice == "3"
    if args.local and args.provider != "napcat":
        parser.error("--local 仅适用于 NapCat")
    try:
        port = int(
            os.getenv("NAPCAT_WEBUI_PORT", "6099")
            if args.provider == "napcat"
            else os.getenv("SNOWLUMA_VNC_PORT", "16081")
        )
        if not 1 <= port <= 65535:
            raise ValueError
        with ExitStack() as stack:
            client = None if args.local else stack.enter_context(connect_ssh())
            origin = (
                f"http://{LOOPBACK}:{port}"
                if client is None
                else forwarded_origin(stack, client, port)
            )
            path = (
                NapCat.browser_path
                if args.provider == "napcat"
                else SnowLuma.browser_path
            )
            if args.check:
                with build_opener(ProxyHandler({}), NoRedirect).open(
                    origin + path, timeout=6
                ) as response:
                    print(f"{args.provider} 登录页面 HTTP {response.status}")
                return 0
            window = tk.Tk()
            provider = (
                NapCat(
                    origin,
                    lambda prompt: simpledialog.askstring(
                        "NapCat", prompt, show="*", parent=window
                    ),
                )
                if args.provider == "napcat"
                else SnowLuma(origin, client)
            )
            show_login(window, provider)
            window.mainloop()
    except LoginError as exc:
        print(f"[错误] {exc}")
        return 1
    except (OSError, ValueError, paramiko.SSHException, tk.TclError):
        print("[错误] 无法打开 QQ 登录界面，请检查端口、SSH 配置和本机 Python/Tk。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
