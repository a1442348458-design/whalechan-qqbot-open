"""离线检查发布快照与路径保护，不连接或重启服务器。"""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import 更新部署 as deploy_cloud

spec = importlib.util.spec_from_file_location("update_native", Path(__file__).parent / "server/update_native.py")
update_native = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"fcntl": SimpleNamespace()}):
    spec.loader.exec_module(update_native)


class CloudDeployTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"FA_HOST": "203.0.113.10"}))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "project"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        for name, content in {
            "backend/main.py": "print('server')\n",
            "backend/app/sample.py": "VALUE = 1\n",
            "backend/env/.env.prod": "SECRET=must-stay-local",
            "deploy/fa_deploy": "private-key-must-stay-local",
            "backend/qq_plugins/ai_emoji/emojis.json": '{"emojis": []}',
            "backend/qq_plugins/ai_emoji/images/user.png": "image-data",
            "backend/qq_plugins/hello/plugin.py": "# new plugin",
            "frontend/web/dist/index.html": "new-page",
            "deploy/server/update_native.py": "# server helper",
            ".gitignore": "backend/env/\nfrontend/web/dist/\ndeploy/fa_deploy\n",
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "backend/main.py", "backend/app/sample.py"], check=True)

    def test_snapshot_includes_unchanged_tracked_and_new_code(self):
        files = deploy_cloud.source_files(self.root)
        self.assertIn("backend/main.py", files)
        self.assertIn("backend/app/sample.py", files)
        self.assertIn("backend/qq_plugins/hello/plugin.py", files)
        self.assertNotIn("backend/env/.env.prod", files)
        self.assertNotIn("backend/qq_plugins/ai_emoji/emojis.json", files)
        self.assertNotIn("backend/qq_plugins/ai_emoji/images/user.png", files)
        self.assertNotIn("deploy/fa_deploy", files)

    def test_migrations_must_be_tracked_to_enter_release(self):
        name = "backend/app/alembic/versions/new.py"
        path = self.root / name
        path.parent.mkdir(parents=True)
        path.write_text("# migration", encoding="utf-8")
        self.assertNotIn(name, deploy_cloud.source_files(self.root))
        subprocess.run(["git", "-C", str(self.root), "add", name], check=True)
        self.assertIn(name, deploy_cloud.source_files(self.root))

    def test_package_hashes_and_remote_unpack(self):
        release = Path(self.temp.name) / "release"
        archive, manifest = deploy_cloud.package(self.root, release, True)
        self.assertIn("backend/dist/index.html", manifest)
        self.assertEqual(manifest["backend/dist/index.html"], hashlib.sha256(b"new-page").hexdigest())
        (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        unpacked = update_native.unpack(self.root, release, checksum)
        self.assertEqual(unpacked, manifest)
        self.assertEqual((release / "payload/backend/dist/index.html").read_text(), "new-page")

    def test_backend_only_excludes_frontend(self):
        _, manifest = deploy_cloud.package(self.root, Path(self.temp.name) / "release", False)
        self.assertFalse(any(name.startswith("backend/dist/") for name in manifest))

    def test_incremental_archive_reuses_only_matching_server_files(self):
        plugin = "backend/qq_plugins/hello/plugin.py"
        for attempt, drifted in enumerate((False, True)):
            with self.subTest(drifted=drifted):
                release = Path(self.temp.name) / f"incremental-{attempt}"
                release.mkdir()
                entries = deploy_cloud.release_entries(self.root, include_web=False)
                manifest = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in entries.items()}
                (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                archive = release / "release.tar.gz"
                with tarfile.open(archive, "w:gz") as delta:
                    delta.add(entries[plugin], arcname=plugin, recursive=False)
                digest = hashlib.sha256(archive.read_bytes()).hexdigest()
                if drifted:
                    entries["backend/main.py"].write_text("# modified on server", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "发布文件校验失败"):
                        update_native.unpack(self.root, release, digest, incremental=True)
                else:
                    self.assertEqual(update_native.unpack(self.root, release, digest, incremental=True), manifest)
                    self.assertTrue((release / "payload" / plugin).is_file())
                    self.assertFalse((release / "payload/backend/main.py").exists())

    def test_frontend_only_packages_and_unpacks_only_web_files(self):
        release = Path(self.temp.name) / "release"
        with patch.object(deploy_cloud, "source_files", side_effect=AssertionError("不应收集后端代码")):
            archive, manifest = deploy_cloud.package(self.root, release, True, include_backend=False)
        self.assertEqual(set(manifest), {"backend/dist/index.html"})
        (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(update_native.unpack(self.root, release, hashlib.sha256(archive.read_bytes()).hexdigest(), frontend_only=True), manifest)

    def test_frontend_only_rejects_backend_files_in_manifest(self):
        release = Path(self.temp.name) / "release"
        archive, manifest = deploy_cloud.package(self.root, release, True)
        (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "只能包含前端文件"):
            update_native.unpack(self.root, release, hashlib.sha256(archive.read_bytes()).hexdigest(), frontend_only=True)

    def test_protected_and_escaping_paths_rejected(self):
        for name in [
            "../outside",
            "/etc/passwd",
            "backend/app/../../env/.env.prod",
            "backend/env/.env.prod",
            "backend/static/upload/a.png",
            "backend/qq_plugins/ai_emoji/emojis.json",
            "backend/qq_plugins/ai_emoji/images/a.png",
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                update_native.destination(self.root, name)

    def test_corrupt_archive_rejected(self):
        release = Path(self.temp.name) / "release"
        deploy_cloud.package(self.root, release, True)
        with self.assertRaisesRegex(ValueError, "SHA256"):
            update_native.unpack(self.root, release, "bad-checksum")

    def test_archive_cannot_smuggle_unlisted_files(self):
        release = Path(self.temp.name) / "release"
        archive, manifest = deploy_cloud.package(self.root, release, False)
        manifest.pop("backend/app/sample.py")
        (release / "manifest.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "清单外"):
            update_native.unpack(self.root, release, hashlib.sha256(archive.read_bytes()).hexdigest())

    def test_missing_web_entry_fails_before_upload(self):
        (self.root / "frontend/web/dist/index.html").unlink()
        with self.assertRaisesRegex(RuntimeError, "index.html"):
            deploy_cloud.package(self.root, Path(self.temp.name) / "release", True)

    def prepare_rollout(self, include_web=True, include_backend=True):
        release = Path(self.temp.name) / "release"
        archive, manifest = deploy_cloud.package(self.root, release, include_web, include_backend=include_backend)
        (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        # 同一个临时目录模拟服务器旧版本，发布包中已经保存了新版本。
        (self.root / "backend/main.py").write_text("old-server", encoding="utf-8")
        (self.root / "backend/qq_plugins/hello/plugin.py").unlink()
        (self.root / "backend/dist").mkdir()
        (self.root / "backend/dist/index.html").write_text("old-page", encoding="utf-8")
        (self.root / "backend/app/removed.py").write_text("old-file", encoding="utf-8")
        (self.root / ".cloud-deploy-files.json").write_text(json.dumps(["backend/app/removed.py"]), encoding="utf-8")
        self.addCleanup(patch.stopall)
        patch.object(update_native, "preflight", return_value=(Path("unused-python"), 8001, [123])).start()
        patch.object(update_native, "require_disk_space").start()
        patch.object(update_native.subprocess, "run").start()
        patch.object(update_native, "stop").start()
        process = Mock()
        process.poll.return_value = None
        patch.object(update_native, "start", return_value=process).start()
        return release, hashlib.sha256(archive.read_bytes()).hexdigest()

    def test_successful_rollout_updates_and_removes_managed_code(self):
        release, digest = self.prepare_rollout()
        with patch.object(update_native, "ready", return_value=True), patch.object(update_native.subprocess, "Popen") as popen:
            update_native.deploy(self.root, release, digest)
        popen.assert_not_called()
        self.assertFalse(list(release.glob("database.sql*")))
        self.assertTrue((release / "production-env.backup").is_file())
        self.assertEqual((self.root / "backend/main.py").read_text(), "print('server')\n")
        self.assertEqual((self.root / "backend/dist/index.html").read_text(), "new-page")
        self.assertFalse((self.root / "backend/app/removed.py").exists())
        self.assertEqual((self.root / "backend/env/.env.prod").read_text(), "SECRET=must-stay-local")
        self.assertEqual((self.root / "backend/qq_plugins/ai_emoji/images/user.png").read_text(), "image-data")

    def test_failed_health_check_restores_previous_release(self):
        release, digest = self.prepare_rollout()
        with patch.object(update_native, "ready", side_effect=[False, True]), self.assertRaisesRegex(RuntimeError, "健康检查"):
            update_native.deploy(self.root, release, digest)
        self.assertEqual((self.root / "backend/main.py").read_text(), "old-server")
        self.assertEqual((self.root / "backend/dist/index.html").read_text(), "old-page")
        self.assertEqual((self.root / "backend/app/removed.py").read_text(), "old-file")
        self.assertFalse((self.root / "backend/qq_plugins/hello/plugin.py").exists())
        self.assertEqual(json.loads((self.root / ".cloud-deploy-files.json").read_text()), ["backend/app/removed.py"])

    def test_backend_only_rollout_keeps_existing_frontend(self):
        release, digest = self.prepare_rollout(include_web=False)
        with patch.object(update_native, "ready", return_value=True):
            update_native.deploy(self.root, release, digest)
        self.assertEqual((self.root / "backend/main.py").read_text(), "print('server')\n")
        self.assertEqual((self.root / "backend/dist/index.html").read_text(), "old-page")
        self.assertFalse((release / "previous-dist").exists())

    def test_frontend_only_rollout_preserves_backend_and_state(self):
        release, digest = self.prepare_rollout(include_backend=False)
        state = (self.root / ".cloud-deploy-files.json").read_bytes()
        with patch.object(update_native, "ready", return_value=True):
            update_native.deploy(self.root, release, digest, frontend_only=True)
        self.assertEqual((self.root / "backend/dist/index.html").read_text(), "new-page")
        self.assertEqual((release / "previous-dist/index.html").read_text(), "old-page")
        self.assertEqual((self.root / "backend/main.py").read_text(), "old-server")
        self.assertEqual((self.root / "backend/app/removed.py").read_text(), "old-file")
        self.assertEqual((self.root / ".cloud-deploy-files.json").read_bytes(), state)
        self.assertFalse((release / "database.sql").exists())
        self.assertFalse((release / "database.sql.gz").exists())
        self.assertFalse((release / "production-env.backup").exists())
        update_native.subprocess.run.assert_not_called()

    def test_disk_full_fails_before_service_stop(self):
        with patch.object(update_native.shutil, "disk_usage", return_value=SimpleNamespace(free=100)), \
             patch.object(update_native, "stop") as stop:
            with self.assertRaisesRegex(RuntimeError, "磁盘空间不足"):
                update_native.preflight(self.root)
            stop.assert_not_called()

    def test_disk_filled_by_backup_fails_before_stop(self):
        release, digest = self.prepare_rollout()
        update_native.require_disk_space.side_effect = RuntimeError("服务器磁盘空间不足")
        with self.assertRaisesRegex(RuntimeError, "磁盘空间不足"):
            update_native.deploy(self.root, release, digest)
        update_native.stop.assert_not_called()
        self.assertEqual((self.root / "backend/main.py").read_text(), "old-server")

    def make_releases(self):
        store = self.root.parent / "Whale-Chan-releases"
        store.mkdir()
        releases = []
        for index in range(4):
            release = store / f"20261029-12000{index}-test"
            release.mkdir()
            (release / "previous-files.tar.gz").write_bytes(b"snapshot")
            (release / "database.sql.gz").write_bytes(b"database")
            releases.append(release)
        proc = self.root.parent / "fake-proc"
        proc.mkdir()
        return store, releases, proc

    def test_release_rotation_keeps_only_latest_snapshot(self):
        store, releases, proc = self.make_releases()
        unknown = store / "personal-files"
        unknown.mkdir()
        old_style = store / "20261020-120000"
        old_style.mkdir()
        update_native.prune_releases(self.root, proc_root=proc)
        self.assertEqual(sorted(p.name for p in store.iterdir()), [releases[-1].name, "personal-files"])

    def test_release_rotation_keeps_upload_until_new_snapshot_is_ready(self):
        store, releases, proc = self.make_releases()
        upload = store / "20261029-130000-upload"
        upload.mkdir()
        update_native.prune_releases(self.root, keep_release=upload, proc_root=proc)
        self.assertTrue(upload.exists())
        self.assertTrue(releases[-1].exists())
        (upload / "previous-files.tar.gz").write_bytes(b"new snapshot")
        update_native.prune_releases(self.root, keep_release=upload, proc_root=proc)
        self.assertEqual(list(store.iterdir()), [upload])

    def test_in_use_release_retains_environment_but_not_old_backups(self):
        _, releases, proc = self.make_releases()
        runtime = releases[0] / "venv"
        runtime.mkdir()
        (runtime / "python").write_bytes(b"runtime")
        link = self.root / "backend/.venv"
        try:
            link.symlink_to(runtime, target_is_directory=True)
        except OSError:
            self.skipTest("创建符号链接需要本机权限")
        update_native.prune_releases(self.root, proc_root=proc)
        self.assertTrue((runtime / "python").exists())
        self.assertFalse((releases[0] / "database.sql.gz").exists())

    def test_old_environment_does_not_preserve_chain_of_older_rollbacks(self):
        _, releases, proc = self.make_releases()
        for release in releases:
            (release / "venv").mkdir()
        try:
            (releases[-1] / "previous-venv").symlink_to(releases[1] / "venv", target_is_directory=True)
            (releases[1] / "previous-venv").symlink_to(releases[0] / "venv", target_is_directory=True)
        except OSError:
            self.skipTest("创建符号链接需要本机权限")
        update_native.prune_releases(self.root, proc_root=proc)
        self.assertTrue((releases[1] / "venv").exists())
        self.assertFalse(releases[0].exists())
        self.assertFalse((releases[0] / "previous-files.tar.gz").exists())
        self.assertTrue(releases[-1].exists())

    def test_open_release_log_is_protected(self):
        _, releases, proc = self.make_releases()
        log = releases[0] / "backend.log"
        log.write_bytes(b"running")
        fd = proc / "123/fd"
        fd.mkdir(parents=True)
        try:
            (fd / "1").symlink_to(log)
        except OSError:
            self.skipTest("创建符号链接需要本机权限")
        update_native.prune_releases(self.root, proc_root=proc)
        self.assertEqual(log.read_bytes(), b"running")
        self.assertFalse((releases[0] / "database.sql.gz").exists())

    def test_frontend_only_failure_restores_page_without_touching_backend(self):
        release, digest = self.prepare_rollout(include_backend=False)
        with patch.object(update_native, "ready", side_effect=[False, True]), self.assertRaisesRegex(RuntimeError, "健康检查"):
            update_native.deploy(self.root, release, digest, frontend_only=True)
        self.assertEqual((self.root / "backend/dist/index.html").read_text(), "old-page")
        self.assertEqual((self.root / "backend/main.py").read_text(), "old-server")
        self.assertEqual((self.root / "backend/app/removed.py").read_text(), "old-file")
        self.assertEqual(json.loads((self.root / ".cloud-deploy-files.json").read_text()), ["backend/app/removed.py"])

    def test_deployment_key_missing_or_public_is_rejected(self):
        with patch.object(deploy_cloud, "ROOT", self.root), patch.dict(os.environ, {"FA_KEY": ""}):
            self.assertEqual(deploy_cloud.deployment_key(), (self.root / "deploy/fa_deploy").resolve())
            (self.root / "deploy/fa_deploy").unlink()
            with self.assertRaisesRegex(RuntimeError, "未找到部署私钥"):
                deploy_cloud.deployment_key()
        public = self.root / "deploy/fa_deploy.pub"
        public.write_text("public-key")
        with patch.dict(os.environ, {"FA_KEY": str(public)}), self.assertRaisesRegex(RuntimeError, "公钥"):
            deploy_cloud.deployment_key()

    def test_missing_key_fails_before_build_or_packaging(self):
        with (
            patch.object(deploy_cloud, "prepare_runtime", side_effect=RuntimeError("未找到部署私钥")),
            patch.object(deploy_cloud, "build_web") as build,
            patch.object(deploy_cloud, "package") as package,
            self.assertRaisesRegex(RuntimeError, "未找到部署私钥"),
        ):
            deploy_cloud.main(["--backend-only"])
        build.assert_not_called()
        package.assert_not_called()

    def test_main_deployment_modes_build_and_package_selected_files(self):
        for option, web, backend in [("--frontend-only", True, False), ("--backend-only", False, True), ("--all", True, True)]:
            with (
                self.subTest(option=option),
                patch.object(deploy_cloud, "ROOT", self.root),
                patch.object(deploy_cloud, "OUTPUT", Path(self.temp.name) / "release"),
                patch.object(deploy_cloud, "build_web") as build,
                patch.object(deploy_cloud, "connect") as connect,
            ):
                self.assertEqual(deploy_cloud.main([option, "--dry-run"]), 0)
                self.assertEqual(build.call_count, int(web))
                connect.assert_not_called()
                manifest = json.loads((deploy_cloud.OUTPUT / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual("backend/main.py" in manifest, backend)
                self.assertEqual("backend/dist/index.html" in manifest, web)

    def test_frontend_only_mode_is_forwarded_to_server(self):
        client = MagicMock()
        with (
            patch.object(deploy_cloud, "ROOT", self.root),
            patch.object(deploy_cloud, "OUTPUT", Path(self.temp.name) / "release"),
            patch.object(deploy_cloud, "prepare_runtime", return_value=None),
            patch.object(deploy_cloud, "build_web"),
            patch.object(deploy_cloud, "connect", return_value=client),
            patch.object(deploy_cloud, "remote_run") as remote,
            patch.object(deploy_cloud, "upload_incremental", return_value=("digest", 1, 100)),
        ):
            self.assertEqual(deploy_cloud.main(["--frontend-only"]), 0)
        self.assertIn("--frontend-only", remote.call_args.args[1])
        self.assertIn("--incremental", remote.call_args.args[1])
        client.close.assert_called_once()

    def test_unchanged_incremental_release_keeps_running_backend(self):
        release = Path(self.temp.name) / "unchanged"
        release.mkdir()
        entries = deploy_cloud.release_entries(self.root, include_web=False)
        manifest = {name: deploy_cloud.file_hash(path) for name, path in entries.items()}
        (self.root / ".cloud-deploy-files.json").write_text(json.dumps(list(manifest)), encoding="utf-8")
        (release / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        archive = release / "release.tar.gz"
        deploy_cloud.write_archive(archive, {})
        with (
            patch.object(update_native, "preflight", return_value=(Path("python"), 8001, [123])),
            patch.object(update_native, "healthy", return_value=True),
            patch.object(update_native, "backup") as backup,
            patch.object(update_native, "stop") as stop,
        ):
            update_native.deploy(self.root, release, deploy_cloud.file_hash(archive), incremental=True)
        assert (release / "no-changes").is_file()
        backup.assert_not_called()
        stop.assert_not_called()

    def test_frontend_delta_reuses_unchanged_files_and_omits_old_assets(self):
        dist = self.root / "backend/dist"
        dist.mkdir()
        (dist / "index.html").write_text("existing page", encoding="utf-8")
        (dist / "old.js").write_text("obsolete", encoding="utf-8")
        payload = Path(self.temp.name) / "payload"
        staged = payload / "backend/dist"
        staged.mkdir(parents=True)
        (staged / "new.js").write_text("new", encoding="utf-8")
        manifest = {
            "backend/dist/index.html": deploy_cloud.file_hash(dist / "index.html"),
            "backend/dist/new.js": deploy_cloud.file_hash(staged / "new.js"),
        }
        self.assertTrue(update_native.stage_frontend(self.root, payload, manifest, incremental=True))
        self.assertEqual(sorted(path.name for path in staged.iterdir()), ["index.html", "new.js"])

    def test_conflicting_modes_fail_before_build_or_connection(self):
        for options in [("--frontend-only", "--backend-only"), ("--frontend-only", "--all"), ("--frontend-only", "--install-deps")]:
            with (
                self.subTest(options=options),
                patch.object(deploy_cloud, "build_web") as build,
                patch.object(deploy_cloud, "connect") as connect,
                self.assertRaises(SystemExit) as error,
            ):
                deploy_cloud.main(list(options))
            self.assertEqual(error.exception.code, 2)
            build.assert_not_called()
            connect.assert_not_called()

    def test_menu_choices_are_forwarded_without_showing_menu_again(self):
        for choice, option in [("1", "--frontend-only"), ("2", "--backend-only"), ("3", "--all")]:
            with (
                self.subTest(choice=choice),
                patch("builtins.input", return_value=choice) as prompt,
                patch.object(deploy_cloud, "log"),
                patch.object(deploy_cloud, "prepare_runtime", return_value=0) as runtime,
            ):
                self.assertEqual(deploy_cloud.main(["--interactive"]), 0)
                runtime.assert_called_once_with([option])
                prompt.assert_called_once()

    def test_menu_reprompts_for_invalid_input(self):
        with patch("builtins.input", side_effect=["x", "", " 2 "]) as prompt, patch.object(deploy_cloud, "log"):
            self.assertEqual(deploy_cloud.select_mode(), "--backend-only")
        self.assertEqual(prompt.call_count, 3)

    def test_menu_cancel_never_prepares_or_connects(self):
        for response in ["0", EOFError(), KeyboardInterrupt()]:
            with (
                self.subTest(response=repr(response)),
                patch("builtins.input", side_effect=[response]),
                patch.object(deploy_cloud, "log"),
                patch.object(deploy_cloud, "prepare_runtime") as runtime,
                patch.object(deploy_cloud, "connect") as connect,
            ):
                self.assertEqual(deploy_cloud.main(["--interactive"]), 0)
                runtime.assert_not_called()
                connect.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows 批处理入口")
    def test_windows_launcher_displays_complete_menu_and_exits(self):
        launcher = Path(deploy_cloud.__file__).with_suffix(".bat")
        launcher.read_bytes().decode("ascii")
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", str(launcher)], input="0\n\n", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=15, cwd=self.temp.name,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for line in ["[1] 仅部署前端", "[2] 仅部署后端", "[3] 前后端一起部署", "[0] 退出"]:
            self.assertIn(line, result.stdout)
        self.assertEqual(result.stderr, "")

    def test_backup_failure_never_stops_running_backend(self):
        release, digest = self.prepare_rollout()
        with patch.object(update_native, "backup", side_effect=RuntimeError("backup failed")), self.assertRaisesRegex(RuntimeError, "backup failed"):
            update_native.deploy(self.root, release, digest)
        update_native.stop.assert_not_called()
        self.assertEqual((self.root / "backend/main.py").read_text(), "old-server")

    def test_system_python_switches_before_building(self):
        python = self.root / "backend/.venv" / ("Scripts/python.exe" if deploy_cloud.os.name == "nt" else "bin/python")
        python.parent.mkdir(parents=True)
        python.write_text("placeholder")
        with (
            patch.object(deploy_cloud, "ROOT", self.root),
            patch.object(deploy_cloud.sys, "prefix", str(self.root / "system-python")),
            patch.object(deploy_cloud.subprocess, "run", return_value=SimpleNamespace(returncode=7)) as run,
            patch.object(deploy_cloud, "build_web") as build,
            patch.object(deploy_cloud, "connect") as connect,
        ):
            self.assertEqual(deploy_cloud.main(["--backend-only"]), 7)
        self.assertEqual(run.call_args.args[0], [str(python), str(Path(deploy_cloud.__file__).resolve()), "--backend-only"])
        build.assert_not_called()
        connect.assert_not_called()

    def test_forget_host_key_only_clears_target_host(self):
        import paramiko

        known = Path(self.temp.name) / "known_hosts"
        known.write_text("", encoding="utf-8")
        keys = paramiko.HostKeys(str(known))
        keys.add("203.0.113.10", "ssh-ed25519", paramiko.RSAKey.generate(1024))
        keys.add("[203.0.113.10]:2222", "ssh-ed25519", paramiko.RSAKey.generate(1024))
        keys.add("10.0.0.9", "ssh-ed25519", paramiko.RSAKey.generate(1024))
        keys.save(str(known))
        with patch.object(deploy_cloud, "KNOWN_HOSTS", known):
            self.assertEqual(deploy_cloud.forget_host_key(paramiko, "203.0.113.10", 2222), 2)
            self.assertEqual(deploy_cloud.forget_host_key(paramiko, "203.0.113.10", 2222), 0)
        self.assertEqual(list(paramiko.HostKeys(str(known)).keys()), ["10.0.0.9"])

    def ssh_fake(self, client):
        import paramiko

        return SimpleNamespace(SSHClient=Mock(return_value=client), HostKeys=paramiko.HostKeys,
                               AutoAddPolicy=paramiko.AutoAddPolicy,
                               BadHostKeyException=paramiko.BadHostKeyException, SSHException=paramiko.SSHException)

    def test_changed_host_key_reports_how_to_recover(self):
        import paramiko

        client = MagicMock()
        client.connect.side_effect = paramiko.BadHostKeyException(
            "203.0.113.10", paramiko.RSAKey.generate(1024), paramiko.RSAKey.generate(1024))
        with (
            patch.object(deploy_cloud, "ensure_ssh_dependencies", return_value=self.ssh_fake(client)),
            patch.object(deploy_cloud, "KNOWN_HOSTS", Path(self.temp.name) / "known_hosts"),
            patch.object(deploy_cloud, "ROOT", self.root),
            self.assertRaisesRegex(RuntimeError, "主机密钥") as error,
        ):
            deploy_cloud.connect(SimpleNamespace(host="203.0.113.10", trust_host_key=False))
        message = str(error.exception)
        self.assertIn("SHA256:", message)
        self.assertIn("--trust-host-key", message)
        client.close.assert_called_once()

    def test_first_connection_records_and_reports_host_key(self):
        import paramiko

        client = MagicMock()
        client.get_host_keys.return_value.lookup.return_value = None
        client.get_transport.return_value.get_remote_server_key.return_value = paramiko.RSAKey.generate(1024)
        known = Path(self.temp.name) / "known_hosts"
        with (
            patch.object(deploy_cloud, "ensure_ssh_dependencies", return_value=self.ssh_fake(client)),
            patch.object(deploy_cloud, "KNOWN_HOSTS", known),
            patch.object(deploy_cloud, "ROOT", self.root),
            patch.object(deploy_cloud, "log") as log,
        ):
            deploy_cloud.connect(SimpleNamespace(host="203.0.113.10", trust_host_key=False))
        client.save_host_keys.assert_called_once_with(str(known))
        self.assertIn("SHA256:", log.call_args.args[0])

    def test_trust_host_key_clears_record_before_connecting(self):
        client = MagicMock()
        client.get_host_keys.return_value.lookup.return_value = {}
        with (
            patch.object(deploy_cloud, "ensure_ssh_dependencies", return_value=self.ssh_fake(client)),
            patch.object(deploy_cloud, "KNOWN_HOSTS", Path(self.temp.name) / "known_hosts"),
            patch.object(deploy_cloud, "ROOT", self.root),
            patch.object(deploy_cloud, "log"),
            patch.object(deploy_cloud, "forget_host_key", return_value=1) as forget,
        ):
            deploy_cloud.connect(SimpleNamespace(host="203.0.113.10", trust_host_key=True))
        forget.assert_called_once()
        client.connect.assert_called_once()

    def test_present_ssh_dependency_is_not_reinstalled(self):
        module = SimpleNamespace(SSHClient=Mock())
        with patch.object(deploy_cloud.importlib, "import_module", return_value=module), patch.object(deploy_cloud.subprocess, "run") as run:
            self.assertIs(deploy_cloud.ensure_ssh_dependencies(), module)
        run.assert_not_called()

    def test_missing_paramiko_installs_into_current_interpreter_with_uv(self):
        module = SimpleNamespace(SSHClient=Mock())
        with (
            patch.object(deploy_cloud.importlib, "import_module", side_effect=[ModuleNotFoundError(name="paramiko"), module]),
            patch.object(deploy_cloud.shutil, "which", return_value="uv"),
            patch.object(deploy_cloud.subprocess, "run") as run,
        ):
            self.assertIs(deploy_cloud.ensure_ssh_dependencies(), module)
        run.assert_called_once_with(["uv", "pip", "install", "--python", sys.executable, "paramiko==5.0.0"], check=True)

    def test_pip_fallback_uses_current_interpreter(self):
        module = SimpleNamespace(SSHClient=Mock())
        with (
            patch.object(deploy_cloud.importlib, "import_module", side_effect=[ModuleNotFoundError(name="paramiko"), module]),
            patch.object(deploy_cloud.shutil, "which", return_value=None),
            patch.object(deploy_cloud.importlib.util, "find_spec", return_value=object()),
            patch.object(deploy_cloud.subprocess, "run") as run,
        ):
            self.assertIs(deploy_cloud.ensure_ssh_dependencies(), module)
        run.assert_called_once_with([sys.executable, "-m", "pip", "install", "paramiko==5.0.0"], check=True)

    def test_dependency_failure_aborts_before_frontend_build(self):
        with (
            patch.object(deploy_cloud, "prepare_runtime", side_effect=RuntimeError("dependency install failed")),
            patch.object(deploy_cloud, "build_web") as build,
            patch.object(deploy_cloud, "package") as package,
            self.assertRaisesRegex(RuntimeError, "dependency install failed"),
        ):
            deploy_cloud.main([])
        build.assert_not_called()
        package.assert_not_called()


if __name__ == "__main__":
    unittest.main()
