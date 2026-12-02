"""由根目录 更新部署.py 上传执行；面向现有 Python + Docker MySQL/Redis 环境。"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path, PurePosixPath


def log(message):
    print(message, flush=True)


def destination(root, name):
    path = PurePosixPath(name)
    prefixes = ("backend/app/", "backend/sql/", "backend/templates/", "backend/qq_plugins/", "backend/requirements/", "backend/data/ip2region/", "backend/dist/")
    allowed = name.startswith(prefixes) or name in {"backend/main.py", "backend/alembic.ini", "backend/banner.txt", "backend/requirements.txt", "backend/pyproject.toml", "backend/uv.lock"}
    if not allowed or path.is_absolute() or ".." in path.parts or "\\" in name or any(part.startswith(".env") for part in path.parts):
        raise ValueError(f"发布路径不允许：{name}")
    if name.startswith("backend/qq_plugins/ai_emoji/") and ("images" in path.parts or path.name == "emojis.json"):
        raise ValueError("发布清单不允许覆盖运行中的表情库")
    target = root / name
    if not target.resolve().is_relative_to(root.resolve()) or target.is_symlink():
        raise ValueError(f"发布路径超出项目目录或为符号链接：{name}")
    return target


def backend_processes(backend):
    found = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if Path(os.readlink(proc / "cwd")).resolve() == backend.resolve() and b"main.py" in args and b"run" in args and b"--env=prod" in args:
                found.append(int(proc.name))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return found


def preflight(root):
    require_disk_space(root)
    backend = root / "backend"
    python = backend / ".venv/bin/python"
    if not python.is_file() or not (backend / "env/.env.prod").is_file():
        raise RuntimeError("未找到云端虚拟环境或生产配置，此脚本仅用于更新已有原生部署")
    result = subprocess.check_output(
        [str(python), "-c", "import json; from app.config.setting import settings; print(json.dumps({'port':settings.SERVER_PORT}))"], cwd=backend, env=dict(os.environ, ENVIRONMENT="prod"), text=True
    )
    port = int(json.loads(result)["port"])
    processes = backend_processes(backend)
    if len(processes) > 1:
        raise RuntimeError(f"存在多个后端主进程，请先核查：{processes}")
    log(f"PREFLIGHT_OK 项目={root} 端口={port} 后端主进程={processes}")
    return python, port, processes


def require_disk_space(root, minimum=2 * 1024**3):
    free = shutil.disk_usage(root).free
    if free < minimum:
        raise RuntimeError(f"服务器磁盘空间不足：可用 {free / 1024**3:.2f} GiB，至少需要 {minimum / 1024**3:.1f} GiB；请先清理缓存或压缩历史备份，尚未停止服务")


def prune_releases(root, keep_release=None, proc_root=Path("/proc"), dry_run=False):
    """只保留最近一次回滚快照；运行环境和打开的日志不删除。"""
    store = root.parent / "Whale-Chan-releases"
    if not store.exists():
        return
    if store.is_symlink() or store.resolve().parent != root.parent.resolve():
        raise RuntimeError("发布目录位置异常，拒绝清理")
    releases = sorted(p for p in store.iterdir() if not p.is_symlink() and p.is_dir()
                      and re.fullmatch(r"\d{8}-\d{6}(?:-[A-Za-z0-9_-]+)?", p.name))
    snapshots = [p for p in releases if (p / "previous-files.tar.gz").is_file()]
    latest = snapshots[-1] if snapshots else None
    protected = {p for p in (latest, keep_release) if p is not None}
    uploading = {
        path for path in releases
        if (marker := path / ".uploading").is_file() and time.time() - marker.stat().st_mtime < 1800
    }
    protected.update(uploading)

    def protect_reference(path):
        try:
            resolved = path.resolve()
            relative = resolved.relative_to(store.resolve())
            if relative.parts:
                protected.add(store / relative.parts[0])
        except (OSError, ValueError, RuntimeError):
            pass

    protect_reference(root / "backend/.venv")
    # /proc 中打开的发布日志和运行路径，可能仍属于旧发布目录。
    for proc in proc_root.iterdir():
        if not proc.name.isdigit():
            continue
        protect_reference(proc / "cwd")
        protect_reference(proc / "exe")
        try:
            for fd in (proc / "fd").iterdir():
                protect_reference(fd)
        except (OSError, PermissionError):
            pass
    # 保留回滚时需要的旧环境；它可能是指向更早发布目录的符号链接。
    for path in (latest, keep_release):
        if path is not None:
            for name in ("venv", "previous-venv"):
                protect_reference(path / name)
    obsolete_artifacts = ("database.sql", "database.sql.gz", "database.sql.gz.partial", "database.sql.gz.tmp",
                          "previous-files.tar.gz", "production-env.backup", "release.tar.gz", "payload", "previous-dist")
    removed = 0
    for path in releases:
        if path.resolve().parent != store.resolve():
            raise RuntimeError("待清理目录超出发布目录")
        if path not in protected:
            if not dry_run:
                shutil.rmtree(path)
            removed += 1
        elif path not in {latest, keep_release} and path not in uploading:
            # 被运行环境引用的目录只留环境和日志，不再保留历史备份。
            for name in obsolete_artifacts:
                item = path / name
                if item.is_symlink():
                    continue
                if item.is_dir():
                    if not dry_run:
                        shutil.rmtree(item)
                elif item.is_file():
                    if not dry_run:
                        item.unlink()
    log(f"RELEASE_CLEANUP {'预计删除' if dry_run else '删除'} {removed} 个过期发布目录；保留：{', '.join(sorted(p.name for p in protected))}")


def unpack(root, release, digest, frontend_only=False, incremental=False):
    archive = release / "release.tar.gz"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError("发布包 SHA256 校验失败")
    manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("发布清单不完整")
    if frontend_only:
        if "backend/dist/index.html" not in manifest or any(not name.startswith("backend/dist/") for name in manifest):
            raise ValueError("仅前端发布清单必须包含 index.html，且只能包含前端文件")
    elif "backend/main.py" not in manifest:
        raise ValueError("发布清单不完整")
    for name in manifest:
        destination(root, name)
    payload = release / "payload"
    payload.mkdir()
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        uploaded = {m.name for m in members}
        if len(members) != len(uploaded) or not uploaded <= manifest.keys() or any(not m.isfile() for m in members) or (not incremental and uploaded != manifest.keys()):
            raise ValueError("发布包包含清单外的文件或符号链接")
        tar.extractall(payload, filter="data")
    for name, checksum in manifest.items():
        path = payload / name if name in uploaded else destination(root, name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            raise ValueError(f"发布文件校验失败：{name}")
    return manifest


def backup(root, release, names, frontend_only=False):
    missing = []
    with tarfile.open(release / "previous-files.tar.gz", "w:gz") as tar:
        for name in sorted(names):
            path = destination(root, name)
            if path.is_file():
                tar.add(path, arcname=name, recursive=False)
            else:
                missing.append(name)
    (release / "missing-before.json").write_text(json.dumps(missing), encoding="utf-8")
    if frontend_only:
        log(f"BACKUP_OK {release}（静态页面将在切换时备份）")
        return missing
    shutil.copy2(root / "backend/env/.env.prod", release / "production-env.backup")
    log(f"BACKUP_OK {release}（配置及待替换代码）")
    return missing


def listening(port):
    return len(subprocess.check_output(["ss", "-ltnH", "sport", "=", f":{port}"], text=True).splitlines()) > 0


def stop(processes, port):
    for pid in processes:
        os.kill(pid, signal.SIGTERM)
    for _ in range(30):
        if not listening(port):
            return
        time.sleep(1)
    raise RuntimeError("旧后端未正常退出；未替换文件，请检查端口占用")


def start(backend, release):
    with (release / "backend.log").open("ab") as out:
        process = subprocess.Popen(
            [str(backend / ".venv/bin/python"), "main.py", "run", "--env=prod"],
            cwd=backend,
            env=dict(os.environ, WORKERS="1"),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    (release / "new.pid").write_text(str(process.pid), encoding="utf-8")
    log(f"STARTED_PID {process.pid}")
    return process


def healthy(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/monitor/health/check", timeout=3) as response:
            health = json.load(response)
        if health.get("data", {}).get("db_status") == 1 and health.get("data", {}).get("redis_status") == 1:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as response:
                if response.status == 200:
                    log("HEALTH_OK 后端、首页、MySQL、Redis 正常")
                    return True
    except (OSError, ValueError):
        pass
    return False


def ready(process, port):
    for _ in range(50):
        if process.poll() is not None:
            break
        if healthy(port):
            return True
        time.sleep(2)
    return False


def stage_frontend(root, payload, manifest, incremental):
    web = {name for name in manifest if name.startswith("backend/dist/")}
    if not web:
        return False
    if "backend/dist/index.html" not in web:
        raise ValueError("前端发布清单缺少 index.html")
    if not incremental:
        return True
    dist = root / "backend/dist"
    live = {path.relative_to(root).as_posix() for path in dist.rglob("*") if path.is_file() or path.is_symlink()}
    if live == web and not any((payload / name).is_file() for name in web):
        return False
    for name in web:
        staged = payload / name
        if not staged.is_file():
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination(root, name), staged)
            if hashlib.sha256(staged.read_bytes()).hexdigest() != manifest[name]:
                raise ValueError(f"准备前端文件时内容发生变化：{name}")
    return True


def deploy(root, release, digest, install_deps=False, frontend_only=False, incremental=False):
    if frontend_only and install_deps:
        raise ValueError("仅前端部署不能重建后端依赖")
    python, port, processes = preflight(root)
    manifest = unpack(root, release, digest, frontend_only=frontend_only, incremental=incremental)
    if not frontend_only and (release / "payload/backend").is_dir():
        subprocess.run([str(python), "-m", "compileall", "-q", str(release / "payload/backend")], check=True)
    code = {name for name in manifest if not name.startswith("backend/dist/")}
    state_file = root / ".cloud-deploy-files.json"
    old_state = state_file.read_bytes() if state_file.exists() else None
    previous = set(json.loads(old_state)) if old_state else set()
    # 历史迁移保留，以免旧库的 revision 无法解析；其他文件仅删除此前由本脚本管理的项。
    removed = set() if frontend_only else {name for name in previous - code if not name.startswith("backend/app/alembic/versions/")}
    changed = {
        name for name in code
        if (release / "payload" / name).is_file()
        and (not destination(root, name).is_file()
             or hashlib.sha256(destination(root, name).read_bytes()).hexdigest() != manifest[name])
    }
    include_web = stage_frontend(root, release / "payload", manifest, incremental)
    if incremental and not (changed or removed or include_web or install_deps) and (frontend_only or previous == code):
        if processes and healthy(port):
            (release / "no-changes").touch()
            log("DEPLOY_SKIPPED 内容一致，后端保持运行")
            return
    missing = backup(root, release, changed | removed, frontend_only=frontend_only)
    backend = root / "backend"
    requirements = [name for name in changed if name == "backend/requirements.txt" or name.startswith("backend/requirements/")]
    dependencies_changed = any(
        not (root / name).is_file() or (root / name).read_text(encoding="utf-8").splitlines() != (release / "payload" / name).read_text(encoding="utf-8").splitlines() for name in requirements
    )
    candidate = release / "venv"
    if dependencies_changed or install_deps:
        log("依赖文件变化或指定重建，在独立虚拟环境安装依赖 …")
        subprocess.run([str(python), "-m", "venv", str(candidate)], check=True)
        for name in code - changed:
            if name == "backend/requirements.txt" or name.startswith("backend/requirements/"):
                path = release / "payload" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destination(root, name), path)
        subprocess.run([str(candidate / "bin/python"), "-m", "pip", "install", "-r", str(release / "payload/backend/requirements.txt")], check=True)
    # 备份或依赖安装也可能消耗大量空间，停服前再次检查。
    require_disk_space(root, minimum=1024**3)
    stop(processes, port)
    process = None
    swapped_dist = swapped_venv = False
    try:
        for name in sorted(changed):
            path = destination(root, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(release / "payload" / name, path)
        for name in removed:
            destination(root, name).unlink(missing_ok=True)
        if include_web:
            if (backend / "dist").exists():
                (backend / "dist").rename(release / "previous-dist")
            swapped_dist = True
            (release / "payload/backend/dist").rename(backend / "dist")
        if candidate.exists():
            (backend / ".venv").rename(release / "previous-venv")
            swapped_venv = True
            (backend / ".venv").symlink_to(candidate, target_is_directory=True)
        process = start(backend, release)
        if not ready(process, port):
            raise RuntimeError(f"新版未通过健康检查，日志：{release / 'backend.log'}")
        for name, checksum in manifest.items():
            if hashlib.sha256((root / name).read_bytes()).hexdigest() != checksum:
                raise RuntimeError(f"上线文件校验失败：{name}")
        if not frontend_only:
            temporary = state_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(sorted(code)), encoding="utf-8")
            temporary.replace(state_file)
        log(f"DEPLOY_OK 校验 {len(manifest)} 个文件；备份与日志：{release}")
    except Exception:
        log("更新失败，恢复代码和静态页面 …")
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                # 仅终止本脚本刚启动的独立进程组，包含其 worker。
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        with tarfile.open(release / "previous-files.tar.gz") as tar:
            tar.extractall(root, filter="data")
        for name in missing:
            destination(root, name).unlink(missing_ok=True)
        if swapped_dist:
            if (backend / "dist").exists():
                shutil.rmtree(backend / "dist")
            if (release / "previous-dist").exists():
                (release / "previous-dist").rename(backend / "dist")
        if swapped_venv:
            (backend / ".venv").unlink(missing_ok=True)
            (release / "previous-venv").rename(backend / ".venv")
        if not frontend_only:
            if old_state is None:
                state_file.unlink(missing_ok=True)
            else:
                state_file.write_bytes(old_state)
        restored = start(backend, release)
        log(f"ROLLBACK healthy={ready(restored, port)}；备份目录：{release}")
        raise
    prune_releases(root, keep_release=release)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--prune", action="store_true", help="清理过期发布，仅保留最近一次回滚快照和运行环境")
    parser.add_argument("--release")
    parser.add_argument("--sha256")
    parser.add_argument("--install-deps", action="store_true")
    parser.add_argument("--frontend-only", action="store_true")
    parser.add_argument("--incremental", action="store_true")
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if str(root) == "/" or not root.is_dir():
        raise ValueError("项目目录无效")
    if args.check:
        preflight(root)
        return
    if args.prune:
        with (root / ".cloud-deploy.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            prune_releases(root)
        return
    if not args.release or (not args.sha256 and not args.plan):
        parser.error("发布需要 --release 和 --sha256")
    release = Path(args.release).resolve()
    if release.parent != root.parent / "Whale-Chan-releases":
        raise ValueError("发布目录不在约定的备份目录内")
    os.chmod(release, 0o700)
    if args.plan:
        manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
        changed = []
        for name, checksum in manifest.items():
            path = destination(root, name)
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
                changed.append(name)
        (release / "changed.json").write_text(json.dumps(changed), encoding="utf-8")
        return
    with (root / ".cloud-deploy.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (release / ".uploading").unlink(missing_ok=True)
        prune_releases(root, keep_release=release)
        deploy(root, release, args.sha256, args.install_deps, frontend_only=args.frontend_only, incremental=args.incremental)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        log(f"DEPLOY_FAILED {exc}")
        raise SystemExit(1) from None
