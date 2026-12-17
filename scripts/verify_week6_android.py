"""仅在专用 Android 模拟器上用 HttpURLConnection 复跑第六周 HTTP 场景。"""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from scripts.verify_week5_android import AndroidTransport
from scripts.verify_week5_http import ROOT, check
from scripts.verify_week6_http import run


class MeasuredTransport(AndroidTransport):
    def handle_request(self, request):
        response = super().handle_request(request)
        self.stats["largest_body_bytes"] = max(self.stats["largest_body_bytes"], len(response.content))
        return response


def verify(emulator, port):
    if not re.fullmatch(r"emulator-\d+", emulator) or not 1024 <= port <= 65535:
        raise ValueError("请指定专用模拟器的 emulator-数字 设备名与 ADB 服务端口。")
    adb = ["adb", "-P", str(port), "-s", emulator]

    def property_value(name):
        return subprocess.check_output([*adb, "shell", "getprop", name], timeout=15).strip().decode()

    check(property_value("ro.kernel.qemu") == "1" and property_value("sys.boot_completed") == "1",
          "仅允许在启动完成的专用模拟器上运行")
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ["ANDROID_SDK_ROOT"])
    javac = Path(os.environ["JAVA_HOME"]) / "bin" / ("javac.exe" if os.name == "nt" else "javac")
    d8 = sdk / "cmdline-tools" / "latest" / "bin" / ("d8.bat" if os.name == "nt" else "d8")
    dex = "/data/local/tmp/tongxing-" + uuid4().hex + ".dex"
    stats = {"android_emulators": 1, "physical_devices": 0, "sdk": property_value("ro.build.version.sdk"),
             "http_requests": 0, "largest_body_bytes": 0}
    with TemporaryDirectory(prefix="week6-android-") as temp:
        subprocess.run([javac, "--release", "8", "-Xlint:-options", "-encoding", "UTF-8", "-d", temp,
                        ROOT / "tools" / "Week5Http.java"], check=True, timeout=60)
        subprocess.run([d8, "--min-api", "26", "--output", ".", "Week5Http.class"],
                       check=True, cwd=temp, timeout=60)
        subprocess.run([*adb, "push", Path(temp) / "classes.dex", dex], check=True, timeout=15,
                       stdout=subprocess.DEVNULL)
        try:
            subprocess.run([*adb, "shell", "chmod", "444", dex], check=True, timeout=15)
            summary, samples = run(lambda p: MeasuredTransport(adb, dex, p, stats))
        finally:
            subprocess.run([*adb, "shell", "unlink", dex], check=True, timeout=15)
    for path, actual in (("fixtures/week6-change-previews.json", samples),
                         ("reports/week6-backend-http.json", summary)):
        check(json.loads((ROOT / path).read_text(encoding="utf-8")) == actual, f"复验结果与 {path} 不一致")
    return {**stats, "restored_members": summary["restored_members"], "version": summary["version"],
            "denials": summary["denials"], "exports": summary["exports"], "examples_match": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", required=True, help="adb devices 列出的测试模拟器")
    parser.add_argument("--adb-port", type=int, default=5037)
    args = parser.parse_args()
    print(json.dumps(verify(args.emulator, args.adb_port), ensure_ascii=False, indent=2))
