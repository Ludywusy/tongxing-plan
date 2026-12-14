"""通过一台开发模拟器的 Android HTTP 栈复跑同一组请求，不安装 APK。"""

import argparse
import base64
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from scripts.verify_week5_http import ROOT, check, run


class AndroidTransport(httpx.BaseTransport):
    def __init__(self, adb, dex, port, stats):
        self.stats = stats
        self.port = port
        self.process = subprocess.Popen(
            [*adb, "shell", "-T", "CLASSPATH=" + dex, "app_process", "/data/local/tmp", "Week5Http", str(port)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        line = self.process.stdout.readline().strip()
        if not line.startswith(b"READY "):
            self.close()
            raise RuntimeError("Android HTTP 测试客户端启动失败")
        stats["timezone"] = line.split()[1].decode()

    def handle_request(self, request):
        check(request.url.port == self.port, "服务端口不匹配")
        row = " ".join([
            request.method, request.url.path,
            request.headers.get("authorization", "-").removeprefix("Bearer "),
            request.headers.get("idempotency-key", "-"),
            base64.b64encode(request.content).decode() or "-",
        ])
        self.process.stdin.write((row + "\n").encode("ascii"))
        self.process.stdin.flush()
        parts = self.process.stdout.readline().strip().split()
        check(len(parts) == 3, "模拟器未返回完整结果")
        data = base64.b64decode(parts[2], validate=True)
        check(len(data) == int(parts[1]), "模拟器响应长度不匹配")
        self.stats["http_requests"] += 1
        return httpx.Response(int(parts[0]), content=data)

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=5)
        self.process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", required=True, help="adb devices 列出的 emulator-数字")
    args = parser.parse_args()
    if not re.fullmatch(r"emulator-\d+", args.emulator):
        parser.error("请指定专用模拟器的 emulator-数字 设备名")
    adb = ["adb", "-s", args.emulator]
    if subprocess.check_output([*adb, "shell", "getprop", "ro.kernel.qemu"]).strip() != b"1":
        parser.error("仅可在测试模拟器执行")
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ["ANDROID_SDK_ROOT"])
    javac = Path(os.environ["JAVA_HOME"]) / "bin" / ("javac.exe" if os.name == "nt" else "javac")
    d8 = sdk / "cmdline-tools" / "latest" / "bin" / ("d8.bat" if os.name == "nt" else "d8")
    dex = "/data/local/tmp/tongxing-" + uuid4().hex + ".dex"
    stats = {"android_emulators": 1, "physical_devices": 0, "http_requests": 0,
             "sdk": subprocess.check_output([*adb, "shell", "getprop", "ro.build.version.sdk"]).strip().decode()}
    with TemporaryDirectory(prefix="week5-android-") as temp:
        subprocess.run([javac, "--release", "8", "-Xlint:-options", "-encoding", "UTF-8", "-d", temp,
                        ROOT / "tools" / "Week5Http.java"], check=True)
        subprocess.run([d8, "--min-api", "26", "--output", temp, Path(temp) / "Week5Http.class"], check=True)
        subprocess.run([*adb, "push", Path(temp) / "classes.dex", dex], check=True, stdout=subprocess.DEVNULL)
        try:
            subprocess.run([*adb, "shell", "chmod", "444", dex], check=True)
            evidence = run(lambda port: AndroidTransport(adb, dex, port, stats))
        finally:
            subprocess.run([*adb, "shell", "unlink", dex], check=True)
    stats.update(reload_verified=evidence["reload_verified"], active_version=evidence["active_plan"]["version"],
                 notice_sha256=evidence["notice_sha256"], rejected=evidence["rejected"])
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
