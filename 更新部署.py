"""云服务器一键更新入口：默认发布到当前的原生 Python 部署。"""

import argparse
import base64
import hashlib
import importlib
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "deploy/upload"
# 部署专用 known_hosts：只信任部署目标，不受本机 ~/.ssh/known_hosts 里其它工具旧记录影响。
KNOWN_HOSTS = Path(os.environ.get("FA_KNOWN_HOSTS") or ROOT / "deploy/known_hosts")


def log(message):
    print(message, flush=True)


def ensure_ssh_dependencies():
    """仅在依赖缺失时安装，安装目标始终是本次运行的项目解释器。"""
    try:
        return importlib.import_module("paramiko")
    except ModuleNotFoundError as exc:
        if exc.name != "paramiko":
            raise RuntimeError(f"项目 SSH 依赖不完整（缺少 {exc.name}），请在 backend 执行 uv sync") from exc
    log(f"缺少部署依赖 paramiko，正在安装到：{sys.executable}")
    uv = shutil.which("uv")
    try:
        if uv:
            command = [uv, "pip", "install", "--python", sys.executable, "paramiko==5.0.0"]
        else:
            if importlib.util.find_spec("pip") is None:
                subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], check=True)
            command = [sys.executable, "-m", "pip", "install", "paramiko==5.0.0"]
        subprocess.run(command, check=True)
        importlib.invalidate_caches()
        return importlib.import_module("paramiko")
    except (OSError, subprocess.CalledProcessError, ImportError) as exc:
        raise RuntimeError("无法安装部署依赖 paramiko，请检查网络，或在 backend 执行 uv sync 后重试；尚未构建或发布") from exc


def prepare_runtime(argv):
    """直接使用系统 Python 启动时，先切换到项目环境，避免污染全局 Python。"""
    environment = ROOT / "backend/.venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise RuntimeError("未找到 backend/.venv，请先在 backend 执行 uv sync")
    if Path(sys.prefix).resolve() != environment.resolve():
        log(f"切换到项目 Python：{python}")
        return subprocess.run([str(python), str(Path(__file__).resolve()), *argv], check=False).returncode
    deployment_key()
    ensure_ssh_dependencies()
    return None


def deployment_key():
    """构建、打包前检查私钥；公钥不能用来登录服务器。"""
    key = Path(os.environ.get("FA_KEY") or ROOT / "deploy/fa_deploy").expanduser().resolve()
    if not key.is_file():
        raise RuntimeError(
            f"未找到部署私钥：{key}。请恢复原私钥到该路径，或通过 FA_KEY 指定服务器已授权的私钥；"
            "fa_deploy.pub 是公钥，不能代替私钥。尚未上传或重启服务。"
        )
    if key.suffix.lower() == ".pub":
        raise RuntimeError("FA_KEY 指向了 .pub 公钥，请指定对应的 SSH 私钥；尚未上传或重启服务")
    return key


def managed_file(name):
    """只发布代码及内置资源，云端配置、用户数据不参与覆盖或删除。"""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "__pycache__" in path.parts:
        return False
    if path.suffix in {".pyc", ".db", ".log"} or any(part.startswith(".env") for part in path.parts):
        return False
    if name.startswith("backend/qq_plugins/ai_emoji/") and ("images" in path.parts or path.name == "emojis.json"):
        return False
    return name.startswith(("backend/app/", "backend/sql/", "backend/templates/", "backend/requirements/", "backend/qq_plugins/", "backend/data/ip2region/")) or name in {
        "backend/main.py",
        "backend/alembic.ini",
        "backend/banner.txt",
        "backend/requirements.txt",
        "backend/pyproject.toml",
        "backend/uv.lock",
    }


def source_files(root=ROOT):
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--cached"], cwd=root).decode("utf-8").split("\0")
    untracked = subprocess.check_output(["git", "ls-files", "-z", "--others", "--exclude-standard"], cwd=root).decode("utf-8").split("\0")
    migrations = {name for name in untracked if name.startswith("backend/app/alembic/versions/")}
    if migrations:
        log(f"跳过 {len(migrations)} 个未纳入 Git 的迁移文件；需要发布的迁移请先 git add。")
    return sorted({
        name for name in set(tracked + untracked) - migrations
        if managed_file(name) and (root / name).is_file() and not (root / name).is_symlink()
    })


def build_web(public_url):
    web = ROOT / "frontend/web"
    node = shutil.which("node")
    if not node:
        raise RuntimeError("未找到 Node.js，请先安装项目要求的 Node.js 版本")
    for entry in ("vue-tsc/bin/vue-tsc.js", "vite/bin/vite.js"):
        if not (web / "node_modules" / entry).is_file():
            raise RuntimeError("前端依赖未安装，请先在 frontend/web 执行 pnpm install")
    env = dict(os.environ, VITE_APP_WS_ENDPOINT=public_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1), VITE_BASE_URL="/")
    subprocess.run([node, "node_modules/vue-tsc/bin/vue-tsc.js", "--noEmit", "--skipLibCheck"], cwd=web, env=env, check=True)
    subprocess.run([node, "node_modules/vite/bin/vite.js", "build", "--mode", "production"], cwd=web, env=env, check=True)


def release_entries(root, include_web, include_backend=True):
    files = source_files(root) if include_backend else []
    if include_backend and "backend/main.py" not in files:
        raise RuntimeError("发布快照中缺少 backend/main.py")
    entries = {name: root / name for name in files}
    if include_web:
        dist = root / "frontend/web/dist"
        if not (dist / "index.html").is_file():
            raise RuntimeError("未找到前端构建产物 index.html")
        entries.update({"backend/dist/" + p.relative_to(dist).as_posix(): p for p in dist.rglob("*") if p.is_file() and not p.is_symlink()})
    return entries


def package(root, output, include_web, include_backend=True):
    entries = release_entries(root, include_web, include_backend)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / "release.tar.gz"
    manifest = {name: file_hash(path) for name, path in entries.items()}
    write_archive(archive, entries)
    return archive, manifest


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_archive(archive, entries):
    with tarfile.open(archive, "w:gz") as tar:
        for name, path in sorted(entries.items()):
            tar.add(path, arcname=name, recursive=False)


def upload_incremental(sftp, client, release, helper_command, entries, manifest):
    remote_run(client, shlex.join([*helper_command, "--plan"]))
    with sftp.open(release + "/changed.json") as changed_file:
        changed = json.load(changed_file)
    if not isinstance(changed, list) or any(not isinstance(name, str) or name not in entries for name in changed):
        raise RuntimeError("服务器返回了无效的增量文件清单")
    selected = {name: entries[name] for name in changed}
    if any(file_hash(path) != manifest[name] for name, path in selected.items()):
        raise RuntimeError("文件在生成发布清单后发生变化，请重新执行发布")
    with TemporaryDirectory(dir=OUTPUT) as directory:
        archive = Path(directory) / "incremental.tar.gz"
        write_archive(archive, selected)
        sftp.put(str(archive), release + "/release.tar.gz")
        return file_hash(archive), len(selected), archive.stat().st_size


def remote_run(client, command):
    """同时读取 stdout/stderr，长时间操作也持续显示进度。"""
    _, out, _ = client.exec_command(command, get_pty=False, timeout=30)
    channel = out.channel
    while True:
        for ready, read in ((channel.recv_ready, channel.recv), (channel.recv_stderr_ready, channel.recv_stderr)):
            if ready():
                print(read(32768).decode("utf-8", "replace"), end="", flush=True)
        if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
            break
        time.sleep(0.1)
    status = channel.recv_exit_status()
    if status:
        raise RuntimeError(f"服务器执行失败，退出码 {status}；请查看上方日志")


def fingerprint(key):
    """公钥的 SHA256 指纹，和 ssh-keygen -lf 的输出一致，便于人工核对。"""
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def forget_host_key(paramiko, host, port):
    """删除本地记录的目标主机密钥，下次连接按首次连接重新信任。返回清除条数。"""
    KNOWN_HOSTS.parent.mkdir(parents=True, exist_ok=True)
    KNOWN_HOSTS.touch(exist_ok=True)
    keys = paramiko.HostKeys(str(KNOWN_HOSTS))
    names = {host, f"[{host}]:{port}"}
    removed = 0
    for name in list(keys.keys()):
        if name in names:
            del keys[name]
            removed += 1
    keys.save(str(KNOWN_HOSTS))
    return removed


def connect(args):
    paramiko = ensure_ssh_dependencies()

    key = deployment_key()
    port = int(os.environ.get("FA_SSH_PORT", "22"))
    if args.trust_host_key:
        removed = forget_host_key(paramiko, args.host, port)
        log(f"已清除本地记录的服务器主机密钥（{removed} 条），本次将重新信任：{args.host}")
    KNOWN_HOSTS.parent.mkdir(parents=True, exist_ok=True)
    KNOWN_HOSTS.touch(exist_ok=True)
    client = paramiko.SSHClient()
    # 只用项目内的 known_hosts：首次连接记录并打印指纹，之后每次连接都校验。
    client.load_host_keys(str(KNOWN_HOSTS))
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    first_time = client.get_host_keys().lookup(args.host if port == 22 else f"[{args.host}]:{port}") is None
    try:
        client.connect(args.host, port=port, username=os.environ.get("FA_USER", "root"), key_filename=str(key),
                       look_for_keys=False, allow_agent=False, timeout=15)
    except paramiko.BadHostKeyException as exc:
        client.close()
        raise RuntimeError(
            f"服务器主机密钥和本地记录不一致：{args.host}\n"
            f"  本地记录：{fingerprint(exc.expected_key)}\n"
            f"  服务器现用：{fingerprint(exc.key)}\n"
            "服务器重装系统、换 IP 或换过主机密钥都会这样。确认这台机器确实是你自己的服务器后，"
            "加上 --trust-host-key 重新部署即可（例如：更新部署.bat --trust-host-key），"
            f"也可以删掉 {KNOWN_HOSTS} 里对应的一行再重试。"
        ) from None
    except paramiko.SSHException as exc:
        client.close()
        raise RuntimeError(f"SSH 连接失败：{exc}（目标 {args.host}:{port}，密钥 {key.name}）") from None
    client.save_host_keys(str(KNOWN_HOSTS))
    if first_time:
        log(f"首次连接，已记录服务器主机密钥 {fingerprint(client.get_transport().get_remote_server_key())}（{KNOWN_HOSTS.name}）")
    client.get_transport().set_keepalive(20)
    return client


def select_mode():
    log("\n========== 更新部署 ==========\n[1] 仅部署前端\n[2] 仅部署后端\n[3] 前后端一起部署\n[0] 退出\n")
    modes = {"1": "--frontend-only", "2": "--backend-only", "3": "--all"}
    while True:
        try:
            choice = input("请选择部署方式 [1/2/3/0]：").strip()
        except (EOFError, KeyboardInterrupt):
            log("\n已取消部署。")
            return None
        if choice == "0":
            return None
        if choice in modes:
            return modes[choice]
        log("无效选项，请输入 1、2、3 或 0。")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description="一键更新云服务器原生部署，保留生产配置和运行数据")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--frontend-only", action="store_true", help="仅更新前端，不更新后端代码或依赖")
    modes.add_argument("--backend-only", action="store_true", help="仅更新后端，不构建或上传前端")
    modes.add_argument("--all", action="store_true", help="同时更新前后端（默认）")
    parser.add_argument("--interactive", action="store_true", help="显示部署选择菜单")
    parser.add_argument("--dry-run", action="store_true", help="构建和打包，检查发布清单，不连接服务器")
    parser.add_argument("--check", action="store_true", help="只检查云端部署条件，不上传或重启")
    parser.add_argument("--install-deps", action="store_true", help="强制重建依赖环境；requirements 文件变化时也会自动重建")
    parser.add_argument("--full-upload", action="store_true", help="上传完整发布包，跳过增量比对")
    parser.add_argument("--trust-host-key", action="store_true", help="忘记本地记录的服务器主机密钥并重新信任（服务器重装或换 IP 后使用）")
    args = parser.parse_args(argv)
    if args.interactive:
        argv = [arg for arg in argv if arg != "--interactive"]
        if not (args.frontend_only or args.backend_only or args.all or args.check):
            mode = select_mode()
            if mode is None:
                return 0
            argv.append(mode)
        args = parser.parse_args(argv)
    if args.frontend_only and args.install_deps:
        parser.error("--frontend-only 不能与 --install-deps 一起使用")
    args.host = os.environ.get("FA_HOST", "").strip()
    if not args.host:
        if not args.dry_run:
            parser.error("请设置 FA_HOST 为要部署的服务器地址")
        args.host = "203.0.113.10"
    public_url = os.environ.get("FA_PUBLIC_URL", f"http://{args.host}:8001").rstrip("/")
    parsed = urlsplit(public_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise RuntimeError("FA_PUBLIC_URL 必须是服务器访问根地址，例如 http://203.0.113.10:8001")
    remote_root = os.environ.get("FA_REMOTE_DIR", "/root/Whale-Chan-QQbot").rstrip("/")
    if not remote_root.startswith("/") or remote_root == "/" or ".." in PurePosixPath(remote_root).parts:
        raise RuntimeError("FA_REMOTE_DIR 必须是服务器上的项目绝对目录")
    log(f"云端目标：{args.host}:{os.environ.get('FA_SSH_PORT', '22')} {remote_root}")
    if not args.dry_run:
        result = prepare_runtime(argv)
        if result is not None:
            return result
    helper = ROOT / "deploy/server/update_native.py"
    if args.check:
        client = connect(args)
        try:
            script = helper.read_text(encoding="utf-8")
            remote_run(client, "python3 -c " + shlex.quote(script) + " --check --root " + shlex.quote(remote_root))
        finally:
            client.close()
        return 0
    if not args.backend_only:
        log("[1/4] 检查类型并构建云端前端 …")
        build_web(public_url)
    incremental = not (args.full_upload or args.dry_run)
    if incremental:
        log("[2/4] 计算发布文件校验清单 …")
        entries = release_entries(ROOT, include_web=not args.backend_only, include_backend=not args.frontend_only)
        manifest = {name: file_hash(path) for name, path in entries.items()}
        OUTPUT.mkdir(parents=True, exist_ok=True)
    else:
        log("[2/4] 打包所选部署内容 …")
        archive, manifest = package(ROOT, OUTPUT, not args.backend_only, include_backend=not args.frontend_only)
        digest = file_hash(archive)
        log(f"发布文件 {len(manifest)} 个，压缩包 {archive.stat().st_size / 1024 / 1024:.1f} MB")
    (OUTPUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.dry_run:
        log(f"检查完成，未连接或修改服务器。发布清单：{OUTPUT / 'manifest.json'}")
        return 0
    client = connect(args)
    release = str(PurePosixPath(remote_root).parent / "Whale-Chan-releases" / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6]))
    try:
        # 上传发布包之前预检，磁盘不足时保留运行中的服务并提前失败。
        remote_run(client, "python3 -c " + shlex.quote(helper.read_text(encoding="utf-8")) + " --prune --root " + shlex.quote(remote_root))
        remote_run(client, "python3 -c " + shlex.quote(helper.read_text(encoding="utf-8")) + " --check --root " + shlex.quote(remote_root))
        log("[3/4] 上传并校验 …")
        transfer_started = time.monotonic()
        remote_run(client, "umask 077; mkdir -p " + shlex.quote(release) + " && touch " + shlex.quote(release + "/.uploading"))
        helper_command = ["python3", release + "/update_native.py", "--root", remote_root, "--release", release]
        with client.open_sftp() as sftp:
            sftp.put(str(helper), release + "/update_native.py")
            with sftp.open(release + "/manifest.json", "w") as out:
                out.write(json.dumps(manifest))
            if incremental:
                digest, count, size = upload_incremental(sftp, client, release, helper_command, entries, manifest)
            else:
                count = len(manifest)
                size = archive.stat().st_size
                sftp.put(str(archive), release + "/release.tar.gz")
        log(f"传输阶段 {time.monotonic() - transfer_started:.2f} 秒，上传 {count}/{len(manifest)} 个文件，压缩包 {size} 字节")
        log("[4/4] 云端备份、更新和健康检查 …")
        command = [*helper_command, "--sha256", digest]
        if incremental:
            command.append("--incremental")
        if args.frontend_only:
            command.append("--frontend-only")
        if args.install_deps:
            command.append("--install-deps")
        activation_started = time.monotonic()
        remote_run(client, shlex.join(command))
        log(f"云端备份、发布和健康检查 {time.monotonic() - activation_started:.2f} 秒")
        if incremental:
            with client.open_sftp() as sftp:
                try:
                    sftp.stat(release + "/no-changes")
                except FileNotFoundError:
                    pass
                else:
                    log("发布完成，服务器文件与本地一致，后端未重启。")
                    return 0
        (OUTPUT / "last-cloud-release.txt").write_text(release, encoding="utf-8")
        scope = "仅前端" if args.frontend_only else "仅后端" if args.backend_only else "前端 + 后端"
        log(
            "\n\n" + "=" * 68 + "\n"
            "                      【 部 署 成 功 】\n"
            + "=" * 68 + "\n"
            f"  本次部署：{scope}\n"
            "  服务状态：后端、首页、MySQL、Redis 健康检查均已通过\n"
            f"  文件校验：{len(manifest)} 个发布文件全部通过\n\n"
            f"  访问地址：{public_url}/\n"
            f"  备份及日志：{release}\n"
            + "=" * 68 + "\n"
        )
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        raise SystemExit(main())
    except Exception as exc:
        log(f"部署失败：{exc}")
        raise SystemExit(1) from None
