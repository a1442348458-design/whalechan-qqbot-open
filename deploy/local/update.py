#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WhaleChan 一键更新部署脚本
用法: 双击 update.bat 运行
"""
import os
import shutil
import subprocess
import sys
import time

# 自动推导项目路径（本脚本位于 deploy/local/）
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(os.path.dirname(SCRIPT_DIR))
FRONTEND = os.path.join(PROJ, "frontend", "web")
BACKEND = os.path.join(PROJ, "backend")
DIST_SRC = os.path.join(FRONTEND, "dist")
DIST_DST = os.path.join(BACKEND, "dist")
VBS_PATH = os.path.join(SCRIPT_DIR, "start-hidden.vbs")
PY_EXE = os.path.join(BACKEND, ".venv", "Scripts", "python.exe")

def run(cmd, cwd=None):
    """执行命令并打印输出"""
    print(f">>> {cmd}")
    result = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.returncode != 0 and result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    return result.returncode

def kill_backend():
    """停止 WhaleChan 后端进程（先精确匹配，失败后回退到粗暴方式）"""
    print("  查找 WhaleChan 后端进程...")
    killed = False

    # 方式1：通过 wmic 精确匹配 CommandLine
    try:
        result = subprocess.run(
            'wmic process where "name=\'python.exe\' or name=\'pythonw.exe\'" get ProcessId,CommandLine /format:csv',
            shell=True, capture_output=True, text=True, encoding="utf-8"
        )
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line or line.startswith("Node"):
                continue
            parts = line.split(",")
            if len(parts) >= 3:
                cmdline = parts[1].strip('"')
                pid = parts[2].strip('"')
                if "main.py" in cmdline and "Whale-Chan" in cmdline:
                    print(f"    停止进程 PID {pid}")
                    subprocess.run(f"taskkill /f /pid {pid}", shell=True, capture_output=True)
                    killed = True
    except Exception as e:
        print(f"    wmic 精确匹配失败: {e}")

    # 方式2：粗暴回退（停止所有 pythonw.exe / python.exe）
    if not killed:
        print("    使用回退方式停止 pythonw.exe / python.exe...")
        subprocess.run("taskkill /f /im pythonw.exe 2>nul", shell=True, capture_output=True)
        subprocess.run("taskkill /f /im python.exe 2>nul", shell=True, capture_output=True)

    time.sleep(2)

def main():
    print("=" * 50)
    print("WhaleChan 项目更新部署")
    print("=" * 50)
    print()

    # 0. 检查环境
    if not os.path.exists(PY_EXE):
        print(f"[错误] 找不到 Python: {PY_EXE}")
        input("按任意键退出...")
        return 1

    # 1. 停止旧进程
    print("[1/4] 停止旧的后端...")
    kill_backend()
    print()

    # 2. 构建前端
    print("[2/4] 构建前端...")
    if not os.path.exists(os.path.join(FRONTEND, "node_modules")):
        print("  未找到 node_modules，先执行 npm install...")
        ret = run("npm install", cwd=FRONTEND)
        if ret != 0:
            print("[错误] npm install 失败")
            input("按任意键退出...")
            return 1

    ret = run("npm run build", cwd=FRONTEND)
    if ret != 0:
        print("[错误] 前端构建失败！")
        input("按任意键退出...")
        return 1
    print("前端构建完成")
    print()

    # 3. 更新后端静态文件
    print("[3/4] 更新后端静态文件...")
    if os.path.exists(DIST_DST):
        print("  删除旧 dist...")
        shutil.rmtree(DIST_DST)
    shutil.copytree(DIST_SRC, DIST_DST)
    print("静态文件已更新")
    print()

    # 4. 启动后端
    print("[4/4] 启动后端...")
    if not os.path.exists(VBS_PATH):
        print(f"[错误] 找不到启动脚本: {VBS_PATH}")
        input("按任意键退出...")
        return 1

    subprocess.Popen(["wscript.exe", VBS_PATH], creationflags=subprocess.CREATE_NO_WINDOW)
    time.sleep(5)
    print("后端已启动")
    print()

    print("=" * 50)
    print("部署完成！管理面板: http://127.0.0.1:8001/")
    print("=" * 50)
    input("按任意键退出...")
    return 0

if __name__ == "__main__":
    sys.exit(main())
