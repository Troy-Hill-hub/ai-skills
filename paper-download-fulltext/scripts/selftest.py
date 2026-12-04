#!/usr/bin/env python
"""环境自检：跑通它，再跑 fetch_papers.py。

只做检查与打印，不改系统、不联网、不启动浏览器。
退出码 0 = 可以开工；1 = 有阻塞项。
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys

OK = 0
BAD = 0
WARN = 0


def line(kind: str, name: str, hint: str = "") -> None:
    global OK, BAD, WARN
    if kind == "ok":
        OK += 1
        print(f"[ OK ] {name}")
    elif kind == "warn":
        WARN += 1
        print(f"[WARN] {name}")
    else:
        BAD += 1
        print(f"[FAIL] {name}")
    if hint:
        print(f"        -> {hint}")


def check(name: str, cond: bool, hint: str = "", soft: bool = False) -> None:
    if cond:
        line("ok", name)
    elif soft:
        line("warn", name, hint)
    else:
        line("bad", name, hint)


def find_chrome() -> str | None:
    cands = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome") or "",
        shutil.which("google-chrome-stable") or "",
        shutil.which("chromium") or "",
    ]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def playwright_browsers_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        default = os.path.join(base, "ms-playwright")
    else:
        default = os.path.join(os.path.expanduser("~"), ".cache", "ms-playwright")
    return os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or default


def main() -> int:
    print("=" * 58)
    print(f"Python {sys.version.split()[0]}")
    print(f"解释器  {sys.executable}")
    print("=" * 58)

    check("Python >= 3.10", sys.version_info[:2] >= (3, 10), "换 3.10+ 的解释器")

    for mod, pkg in (("playwright", "playwright"), ("pypdf", "pypdf"), ("openpyxl", "openpyxl")):
        check(f"依赖 {mod}", importlib.util.find_spec(mod) is not None,
              f"pip install {pkg}   （或 pip install -r requirements.txt）")

    bdir = playwright_browsers_dir()
    has_browser = False
    if os.path.isdir(bdir):
        has_browser = any(n.startswith(("chromium", "chrome")) for n in os.listdir(bdir))
    check("Playwright 浏览器已下载", has_browser,
          "python -m playwright install chromium", soft=True)
    print(f"        查找目录 {bdir}")

    chrome = find_chrome()
    check("系统装有 Chrome（原生启动要用）", chrome is not None,
          "装 Chrome；或用 --exe 指定路径")
    if chrome:
        print(f"        路径 {chrome}")

    profile = os.path.join(os.path.expanduser("~"), ".paper-download-profile")
    try:
        os.makedirs(profile, exist_ok=True)
        probe = os.path.join(profile, ".selftest")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        writable = True
    except Exception:
        writable = False
    check("profile 目录可写", writable, f"检查 {profile} 的权限")

    here = os.path.dirname(os.path.abspath(__file__))
    check("主脚本存在", os.path.exists(os.path.join(here, "fetch_papers.py")),
          "fetch_papers.py 应与 selftest.py 同目录")

    try:
        from pypdf import PdfReader  # noqa: F401
        import pypdf
        print(f"        pypdf {pypdf.__version__}")
    except Exception:
        pass

    print("-" * 58)
    print(f"通过 {OK} / 警告 {WARN} / 阻塞 {BAD}")
    if BAD:
        print("先修阻塞项，再下载。")
        return 1

    print("\n下一步：")
    print('  1) "%s" fetch_papers.py chrome --port 9222' % sys.executable)
    print('  2) "%s" fetch_papers.py sd-login --cdp http://127.0.0.1:9222 --institution "学校英文名"'
          % sys.executable)
    print('  3) "%s" fetch_papers.py from-json --json m.json --out-root ./pdfs --cdp http://127.0.0.1:9222'
          % sys.executable)
    print("\n只有 Wiley/RSC/Springer/ACS 的清单，可跳过 1) 2)，也不要带 --cdp。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
