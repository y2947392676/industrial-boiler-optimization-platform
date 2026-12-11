"""平台运行入口：在 Antigravity 中选择「运行锅炉平台」，点击绿色三角或按 F5。

启动后自动打开浏览器。红色方块 / Shift+F5 停止网页服务和计算进程。
本文件负责启动和显示服务状态；业务代码在 backend 和 frontend/src 中。
"""

import json
import os
from pathlib import Path
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


PROJECT_ROOT = Path(__file__).resolve().parent
PLATFORM_URL = "http://127.0.0.1:8000"
POWERSHELL = str(
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "System32/WindowsPowerShell/v1.0/powershell.exe"
)


def run_launcher(action):
    """复用已有启动器，同时管理 Django 网页服务和后台计算 worker。"""
    environment = os.environ.copy()
    # 入口使用本项目 .local/database.json 选择数据库，端口固定为 8000。
    for key in ("BOILER_PORT", "BOILER_DATABASE_PATH", "BOILER_DB_CONFIG", "BOILER_RUNTIME_DIR"):
        environment.pop(key, None)
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
         "RemoteSigned", "-File", str(PROJECT_ROOT / f"{action}-Demo.ps1")],
        cwd=PROJECT_ROOT,
        env=environment,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    ).returncode


def show_service_status():
    """保持运行会话；只有状态变化时打印，避免终端不断刷屏。"""
    previous = None
    while True:
        try:
            try:
                reply = urlopen(f"{PLATFORM_URL}/api/ops/health/", timeout=3)
            except HTTPError as error:
                # 兼容以 503 返回的健康状态，保留进程以便守护程序恢复服务。
                if error.code != 503:
                    raise
                reply = error
            with reply:
                health = json.load(reply)
            if health.get("application") != "boiler-intelligence":
                raise ValueError("端口 8000 返回了其他应用，停止监视。")
            status = " | ".join(
                f"{label}: {health.get(key, {}).get('status', 'unknown')}"
                for key, label in (("web", "网页"), ("database", "数据库"), ("worker", "计算服务"), ("alerts", "预警监测"), ("trainer", "模型训练"))
            )
        except (URLError, TimeoutError, OSError, ValueError) as error:
            # 连接中断时继续监视，留给现有守护程序执行重启和退避恢复。
            status = f"暂时无法读取服务状态：{error}；继续等待恢复，日志见 tmp/run。"
        if status != previous:
            print(status, flush=True)
            previous = status
        time.sleep(3)


def main():
    exit_code = 0
    try:
        print("正在启动工业锅炉智能优化平台……", flush=True)
        if run_launcher("Start") != 0:
            raise RuntimeError("启动未完成，请查看上方错误信息。")
        print(f"\n平台已启动：{PLATFORM_URL}", flush=True)
        print("停止：点击 IDE 顶部红色方块，或按 Shift+F5。", flush=True)
        print("关闭浏览器不会停止服务。详细日志：tmp/run\n", flush=True)
        show_service_status()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        print(f"\n运行错误：{error}", flush=True)
        exit_code = 1
    finally:
        # Ctrl+C / 正常退出时清理；IDE 强制结束则由 postDebugTask 执行停止任务。
        print("正在停止平台……", flush=True)
        if run_launcher("Stop") != 0:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
