#!/usr/bin/env python
"""按 DOI 批量下载期刊全文 PDF。

用法示例（先跑 selftest.py 自检）：
  # 0) 有 Elsevier(10.1016) 条目时：原生起 Chrome，再用 --cdp 接管（关键步骤）
  python fetch_papers.py chrome --port 9222
  # 1) 首次 / 会话过期：机构登录（账号由用户本人输入）
  python fetch_papers.py sd-login --cdp http://127.0.0.1:9222 --institution "学校英文名"

  # 2) 从 Excel 清单批量下载（列名不同就改 load_xlsx() 里的 pick(...)）
  python fetch_papers.py from-xlsx --xlsx ./papers.xlsx --sheet 文献总表 \
      --out-root ./pdfs --cdp http://127.0.0.1:9222

  # 3) 从 JSON 清单下载
  python fetch_papers.py from-json --json manifest.json --out-root ./pdfs

  # 4) 只下某几篇 / 限定数量 / 指定出版商
  python fetch_papers.py from-json --json m.json --out-root ./pdfs --only AFNa-060 AFNa-079
  python fetch_papers.py from-json --json m.json --out-root ./pdfs --doi-prefix 10.1002

依赖：pip install -r requirements.txt && python -m playwright install chromium
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import sys
import time
import urllib.request

from playwright.async_api import async_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

DEFAULT_PROFILE = os.path.join(os.path.expanduser("~"), ".paper-download-profile")

# 每个出版商的请求间隔（秒）。ScienceDirect 过于密集会 429，必须放宽。
SPACING = {"10.1002": (4, 8), "10.1039": (8, 12), "10.1038": (5, 9),
           "10.1126": (12, 18), "10.1016": (25, 40), "10.1021": (10, 15), "*": (6, 10)}

BLOCK_WORDS = ["are you a robot", "captcha", "problem providing the content",
               "performing security verification", "unusual traffic", "请稍候"]


# ---------------------------------------------------------------- 基础工具

def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def safe_fn(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|]', " ", str(s))
    return re.sub(r"\s+", " ", s).strip()


def target_path(rec: dict, out_root: str) -> str:
    sub = safe_fn(rec.get("dir") or "")
    year = re.sub(r"\D", "", str(rec.get("year") or ""))[:4]
    title = safe_fn(rec.get("title") or "")[:116].strip()
    name = f"{rec.get('id')}_{year}_{title}.pdf" if rec.get("id") else f"{title}.pdf"
    return os.path.join(out_root, sub, safe_fn(name)) if sub else os.path.join(out_root, safe_fn(name))


def pdf_ok(path: str, min_pages: int = 2, min_size: int = 60000) -> bool:
    """校验是不是完整 PDF（截断/HTML 错误页都会在这里被拦下）。"""
    if not os.path.exists(path) or os.path.getsize(path) < min_size:
        return False
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"%PDF":
                return False
    except OSError:
        return False
    try:
        from pypdf import PdfReader
        return len(PdfReader(path, strict=False).pages) >= min_pages
    except Exception:
        return False


def ensure_pdf_external(profile_dir: str) -> None:
    """让 Chrome 下载 PDF 而不是内嵌预览（download 事件才抓得到）。"""
    pref = os.path.join(profile_dir, "Default", "Preferences")
    if not os.path.exists(pref):
        return
    try:
        with open(pref, encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("plugins", {})["always_open_pdf_externally"] = True
        with open(pref, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def crossref_pii(doi: str) -> str | None:
    """Elsevier DOI → PII（文章页地址要用的 S 开头编号）。"""
    try:
        req = urllib.request.Request(f"https://api.crossref.org/works/{doi}",
                                     headers={"User-Agent": "paper-download/1.0 (mailto:none@example.com)"})
        msg = json.load(urllib.request.urlopen(req, timeout=30))["message"]
        for alt in msg.get("alternative-id") or []:
            if alt.startswith("S"):
                return alt
        for link in msg.get("link") or []:
            m = re.search(r"PII:(S\d+)", link.get("URL", ""))
            if m:
                return m.group(1)
    except Exception:
        return None
    return None


def publisher_urls(doi: str) -> list[str]:
    """各出版商可直连的 PDF 地址（按成功率高到低）。"""
    u: list[str] = []
    if doi.startswith("10.1002"):          # Wiley
        u.append(f"https://onlinelibrary.wiley.com/doi/pdfdirect/{doi}?download=true")
    elif doi.startswith("10.1039"):        # RSC
        m = re.match(r"10\.1039/[a-z](\d)([a-z]{2})", doi)
        if m:
            u.append(f"https://pubs.rsc.org/en/content/articlepdf/{2000 + int(m.group(1))}"
                     f"/{m.group(2)}/{doi.split('/')[1]}")
    elif doi.startswith("10.1038"):        # Nature / Springer
        u.append(f"https://link.springer.com/content/pdf/{doi}.pdf")
        u.append(f"https://www.nature.com/articles/{doi.split('/', 1)[1]}.pdf")
    elif doi.startswith("10.1007"):        # Springer 期刊（Rare Met. / Sci. China Chem. / Nano Res. 旧刊号等）
        u.append(f"https://link.springer.com/content/pdf/{doi}.pdf")
        u.append(f"https://link.springer.com/article/{doi}.pdf")
    elif doi.startswith("10.1126"):        # Science / AAAS
        u.append(f"https://www.science.org/doi/pdf/{doi}?download=true")
    elif doi.startswith("10.1021"):        # ACS
        u.append(f"https://pubs.acs.org/doi/pdf/{doi}?download=true")
    return u


# ---------------------------------------------------------------- 下载核心

async def grab(page, ctx, url: str, out: str, timeout_s: int = 45) -> str | None:
    """导航到 url 并把 PDF 落到 out。返回说明字符串，失败返回 None。"""
    dls: list = []
    state = {"html": False}

    def on_dl(d):
        dls.append(d)

    async def on_resp(resp):
        try:
            ct = (resp.headers.get("content-type") or "").lower()
            if resp.request.resource_type == "document" and "text/html" in ct:
                state["html"] = True
            if "application/pdf" in ct:
                await resp.finished()
                body = await resp.body()
                if body[:4] == b"%PDF" and len(body) > 60000:
                    with open(out + ".part", "wb") as f:
                        f.write(body)
                    os.replace(out + ".part", out)
        except Exception:
            pass

    page.on("download", on_dl)
    page.on("response", lambda r: asyncio.ensure_future(on_resp(r)))
    try:
        await page.goto(url, timeout=timeout_s * 1000)
    except Exception:
        pass
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        await page.wait_for_timeout(700)
        if dls:
            try:
                await dls[0].save_as(out)
            except Exception:
                pass
            if pdf_ok(out):
                break
        if pdf_ok(out):
            break
        if state["html"] and not dls:
            await page.wait_for_timeout(1500)
            if not dls and not pdf_ok(out):
                break
    page.remove_listener("download", on_dl)
    if pdf_ok(out):
        return f"{'download' if dls else 'response'} {os.path.getsize(out) // 1024}KB"
    if os.path.exists(out):
        os.remove(out)
    return None


async def page_blocked(page) -> bool:
    try:
        title = (await page.title()).lower()
        body = (await page.inner_text("body"))[:800].lower()
    except Exception:
        return True
    return any(w in body or w in title for w in BLOCK_WORDS)


async def pmc_pdf(page, ctx, doi: str, out: str) -> str | None:
    """Europe PMC / PMC 兜底（适合 Science Advances 等 OA 文章）。"""
    try:
        raw = await page.evaluate("""async (doi) => {
            const u = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:%22"
                    + encodeURIComponent(doi) + "%22&format=json&resultType=core";
            const r = await fetch(u); return await r.text();
        }""", doi)
        res = json.loads(raw).get("resultList", {}).get("result", [])
        if not res:
            return None
        pmcid = res[0].get("pmcid")
        if not pmcid:
            return None
        for url in (f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/",
                    f"https://europepmc.org/articles/{pmcid}?pdf=render"):
            how = await grab(page, ctx, url, out, timeout_s=40)
            if how:
                return f"pmc {how}"
    except Exception:
        return None
    return None


async def fetch_elsevier(page, ctx, rec: dict, out: str) -> str:
    """ScienceDirect：依赖已登录会话；PDF 走 /pdfft 端点，不点按钮。

    两个关键事实（2026-12 实测）：
    - 文章页的 "View PDF" 是无 href 的按钮，click 不产生 download 事件；
      直接导航 `<文章页>/pdfft` 才会让浏览器起下载。不要带 `?isDTMRedir=true`，会超时。
    - 页面出现 "Are you a robot" 不是会话过期，而是启动方式被 Cloudflare 判为自动化。
      此时重试无用，应改用 `chrome` 子命令 + `--cdp`（见 SKILL.md）。
    """
    pii = rec.get("pii") or crossref_pii(rec["doi"])
    if not pii:
        return "no-pii"
    art = f"https://www.sciencedirect.com/science/article/pii/{pii}"
    await page.goto(art, wait_until="domcontentloaded", timeout=90000)
    await page.wait_for_timeout(2500)
    try:
        body = (await page.inner_text("body"))[:1200]
    except Exception:
        body = ""
    low = body.lower()
    if "are you a robot" in low or "captcha" in low or "请稍候" in body:
        return "captcha（自动化指纹被识别，改用 chrome + --cdp）"
    if "problem providing the content" in low:
        return "429（限流，冷却 15-30 分钟）"
    if "Brought to you by" not in body:
        return "no-session（先跑 sd-login）"

    dls: list = []
    h = lambda d: dls.append(d)
    page.on("download", h)
    try:
        try:
            await page.goto(f"{art}/pdfft", wait_until="commit", timeout=60000)
        except Exception:
            pass
        for _ in range(90):
            await page.wait_for_timeout(1000)
            if dls:
                try:
                    await dls[0].save_as(out)
                except Exception:
                    pass
                break
            if pdf_ok(out):
                break
            try:
                cur, title = page.url, await page.title()
            except Exception:
                cur, title = "", ""
            # /pdfft 被拦时会跳到 ?crasolve=1 → craft/capi/cfts/init（Security verification）
            if "crasolve" in cur or "Security verification" in title or "challenge" in cur:
                return "cf-challenge（原生窗口手动过一次验证即可，不要重试）"
    finally:
        page.remove_listener("download", h)
        for extra in ctx.pages[1:]:
            try:
                await extra.close()
            except Exception:
                pass

    if pdf_ok(out):
        return f"ok {os.path.getsize(out) // 1024}KB"
    if os.path.exists(out):
        size = os.path.getsize(out)
        with open(out, "rb") as f:
            head = f.read(5)
        os.remove(out)
        if head[:4] != b"%PDF":
            return f"notpdf {size}B（多为 429 限流页，需冷却 15-30 分钟）"
        return f"truncated {size}B"
    return "no-download"


PDF_TEXTS = re.compile(r"download\s*(pdf|full\s*text)|^\s*pdf\s*$|view\s*pdf|全文|下载", re.I)


async def _find_pdf_el(page):
    """找页面上可见的 PDF 入口（按钮或链接）。"""
    try:
        els = await page.query_selector_all("a, button")
    except Exception:
        return None
    for el in els:
        try:
            if not await el.is_visible():
                continue
            txt = ((await el.inner_text()) or "").strip()
        except Exception:
            continue
        if 0 < len(txt) <= 40 and PDF_TEXTS.search(txt):
            return el
    return None


async def click_pdf(page, ctx, doi: str, out: str) -> str | None:
    """在落地页/预览页上点 PDF 入口。

    应对 sciopen（Nano Research 等，10.26599）这一类：PDF 链接不是静态地址，
    要先打开预览页，再点右上角 `Download PDF`。最多跨 3 层标签。
    """
    if "doi.org" not in page.url:
        try:
            await page.goto(f"https://doi.org/{doi}", wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(3000)
        except Exception:
            return None
    for _ in range(3):
        target = ctx.pages[-1] if len(ctx.pages) > 1 else page
        el = await _find_pdf_el(target)
        if not el:
            return None
        dls: list = []
        h = lambda d: dls.append(d)
        target.on("download", h)
        try:
            await el.click()
        except Exception:
            target.remove_listener("download", h)
            return None
        opened = False
        for _ in range(30):
            await target.wait_for_timeout(700)
            if dls:
                try:
                    await dls[0].save_as(out)
                except Exception:
                    pass
                break
            if len(ctx.pages) > 1:
                opened = True
                break
        target.remove_listener("download", h)
        if pdf_ok(out):
            return f"click-pdf {os.path.getsize(out) // 1024}KB"
        if not opened:
            return None
    return None


async def process(ctx, rec: dict, out: str) -> tuple[bool, str]:
    if pdf_ok(out):
        return True, "exists"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    doi = str(rec.get("doi") or "").strip()
    page = await ctx.new_page()
    note = ""
    try:
        if doi.startswith("10.1016"):
            note = await fetch_elsevier(page, ctx, rec, out)
            return pdf_ok(out), note

        urls = publisher_urls(doi)
        if not urls:                      # 未知出版商：从落地页找 PDF 链接
            try:
                await page.goto(f"https://doi.org/{doi}", wait_until="domcontentloaded", timeout=60000)
                for _ in range(3):
                    cands = await page.eval_on_selector_all(
                        "a", "els=>els.map(e=>e.href).filter(h=>h && (/articlepdf/i.test(h)"
                             "||/\\/doi\\/(pdf|pdfdirect|epdf)\\//i.test(h)||/article-pdf/i.test(h)))")
                    if cands:
                        urls = list(dict.fromkeys(cands))
                        break
                    await page.wait_for_timeout(4000)
            except Exception as e:
                note += f"land-{type(e).__name__} "

        for url in urls:
            how = await grab(page, ctx, url, out, timeout_s=60)
            if how:
                return True, note + how
        how = await click_pdf(page, ctx, doi, out)      # 兜底：预览页点下载
        if how:
            return True, note + how
        if doi.startswith("10.1126"):
            how = await pmc_pdf(page, ctx, doi, out)
            if how:
                return True, note + how
        return False, note + "no-pdf"
    finally:
        for extra in ctx.pages[1:]:
            try:
                await extra.close()
            except Exception:
                pass
        await page.close()


# ---------------------------------------------------------------- 清单读取

def load_xlsx(path: str, sheet: str) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    head = [str(c).strip() if c is not None else "" for c in rows[0]]

    def pick(*names):
        for n in names:
            if n in head:
                return head.index(n)
        return None

    i_id = pick("编号", "ID", "id")
    i_dir = pick("主研究方向", "分类", "目录", "folder")
    i_title = pick("论文题目（原文）", "题目", "title")
    i_doi = pick("DOI", "doi")
    i_year = pick("出版年（WoS）", "年份", "year")
    if i_doi is None:
        sys.exit("清单里找不到 DOI 列")
    out = []
    for r in rows[1:]:
        if not r or i_doi >= len(r) or not r[i_doi]:
            continue
        out.append({
            "id": str(r[i_id]).strip() if i_id is not None and r[i_id] else "",
            "dir": str(r[i_dir]).strip() if i_dir is not None and r[i_dir] else "",
            "title": str(r[i_title] or "").strip() if i_title is not None else "",
            "doi": str(r[i_doi]).strip(),
            "year": str(r[i_year] or "").strip() if i_year is not None else "",
        })
    return out


def load_json(path: str) -> list[dict]:
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("items") or data.get("records") or []
    return data


# ---------------------------------------------------------------- 命令

async def open_browser(p, args):
    """两条路径，决定成败：

    - `--cdp`：接管一个**原生启动**的 Chrome（见 `chrome` 子命令）。navigator.webdriver
      自然为 false，没有 Playwright 注入痕迹，Cloudflare 不再挑战。ScienceDirect 必用。
    - 默认：Playwright 自己 launch。Wiley / RSC / Springer / ACS 基本没问题，Elsevier 会卡验证。
    """
    cdp = getattr(args, "cdp", None)
    if cdp:
        browser = await p.chromium.connect_over_cdp(cdp)
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        log(f"已接管原生 Chrome：{cdp}")
        return browser, ctx
    ensure_pdf_external(args.profile)
    common = dict(args=["--disable-blink-features=AutomationControlled", "--no-first-run",
                        "--no-default-browser-check"])
    try:
        ctx = await p.chromium.launch_persistent_context(
            args.profile, channel="chrome", headless=args.headless, accept_downloads=True,
            locale="zh-CN", viewport={"width": 1440, "height": 950}, **common)
    except Exception:
        log("未找到系统 Chrome，回退到 Playwright 自带 chromium（Elsevier 大概率被拦）")
        ctx = await p.chromium.launch_persistent_context(
            args.profile, headless=args.headless, accept_downloads=True,
            locale="zh-CN", viewport={"width": 1440, "height": 950}, **common)
    await ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
    return None, ctx


async def run_batch(records: list[dict], args) -> None:
    ok, fail = [], []
    async with async_playwright() as p:
        browser, ctx = await open_browser(p, args)
        for i, rec in enumerate(records, 1):
            out = target_path(rec, args.out_root)
            done, note = False, ""
            for attempt in range(3):
                try:
                    done, note = await process(ctx, rec, out)
                except Exception as e:
                    done, note = False, f"exc-{type(e).__name__}"
                if done:
                    break
                log(f"    {rec.get('id') or rec['doi']} 第{attempt + 1}次失败：{note}")
                if "captcha" in note or "429" in note:
                    log("    ↑ 这两类重试无效，跳过（见 SKILL.md「验证码」一节）")
                    break
                await asyncio.sleep(30 * (attempt + 1))
            log(f"[{i}/{len(records)}] {rec.get('id') or rec['doi']:12s} "
                f"{'OK ' if done else 'FAIL'} {note}")
            (ok if done else fail).append(rec.get("id") or rec["doi"])
            pref = next((k for k in SPACING if k != "*" and rec["doi"].startswith(k)), "*")
            await asyncio.sleep(random.uniform(*SPACING[pref]))
        if browser is None:
            await ctx.close()
        else:
            log("浏览器为原生实例，保持运行（不主动关闭）")
    log(f"完成：成功 {len(ok)}，失败 {len(fail)}")
    if fail:
        log("失败清单：" + ", ".join(fail))


async def cmd_sd_login(args) -> None:
    """打开 Chrome，走 Elsevier 机构登录 → 选你的机构 → 机构 SSO/CARSI 登录。

    机构名用 `--institution` 指定，也可设环境变量 `PAPER_INSTITUTION`；
    两者都没有时不自动填，由用户在页面里自己搜。

    强烈建议配 `--cdp` 用原生实例登录：登录与下载同实例、指纹一致，
    不会出现「登录成功但文章页仍弹 Are you a robot」。
    """
    async with async_playwright() as p:
        browser, ctx = await open_browser(p, args)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.sciencedirect.com/user/institution/login?targetURL=%2F",
                        wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(4000)
        for sel in ["button:has-text('Cancel')", "a:has-text('Cancel')",
                    "button:has-text('取消')", "a:has-text('取消')"]:
            el = await page.query_selector(sel)
            if el:
                await el.click()
                break
        await page.wait_for_timeout(3000)
        inst = (getattr(args, "institution", None) or os.environ.get("PAPER_INSTITUTION") or "").strip()
        if inst:
            box = await page.query_selector("input[type='text']")
            if box:
                await box.fill(inst)
                await page.wait_for_timeout(3500)
                opt = await page.query_selector(f"text={inst}")
                if opt:
                    await opt.click()
                else:
                    log(f">>> 下拉里没找到 “{inst}”，请在页面上手动点选")
        else:
            log(">>> 未指定机构：请在页面上搜索并选择你的学校（下次可用 --institution 自动选）")
        log(">>> 请在浏览器窗口完成机构登录（学号/工号 + 密码，或统一身份认证）")
        for _ in range(180):
            await page.wait_for_timeout(4000)
            if "sciencedirect.com" in page.url and not await page_blocked(page):
                log(">>> 登录成功，会话已保存到 profile")
                break
        else:
            log(">>> 等待超时，未检测到登录成功")
        if browser is None:
            await ctx.close()
        else:
            log(">>> 浏览器保持运行，接着跑 --cdp 下载即可")


def cmd_chrome(args) -> None:
    """用原生 chrome.exe 起一个带调试端口的实例（不要让 Playwright 来 launch）。

    这是绕开 Cloudflare 的关键：Playwright launch 会带自动化标记，
    原生启动 + CDP 接管则完全没有，ScienceDirect 一次通过、不弹验证。
    """
    import shutil
    import subprocess

    cands = [args.exe,
             r"C:\Program Files\Google\Chrome\Application\chrome.exe",
             r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
             os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             shutil.which("google-chrome") or "",
             shutil.which("chromium") or ""]
    exe = next((c for c in cands if c and os.path.exists(c)), None)
    if not exe:
        sys.exit("找不到 Chrome，用 --exe 指定完整路径")
    ensure_pdf_external(args.profile)
    url = args.url or "https://www.sciencedirect.com/"
    cmd = [exe, f"--remote-debugging-port={args.port}", f"--user-data-dir={args.profile}",
           "--no-first-run", "--no-default-browser-check",
           "--disable-blink-features=AutomationControlled", url]
    # 独立进程：脚本退出/后台任务结束不会连带关掉浏览器
    kw = {"creationflags": 0x00000008} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
    log(f"Chrome 已启动：端口 {args.port}，profile {args.profile}")
    log(f"后续命令加 --cdp http://127.0.0.1:{args.port}")



def _match_only(rec: dict, wanted: list[str]) -> bool:
    """宽松匹配编号：`Na-003`、`3`、`003` 都能命中 `Na-003`。"""
    rid = str(rec.get("id") or "")
    doi = str(rec.get("doi") or "")
    for w in wanted:
        w = str(w).strip()
        if not w:
            continue
        if w == rid or w == doi:
            return True
        m = re.search(r"\d+$", w)
        if m and re.search(r"0*" + m.group(0) + r"$", rid):
            return True
        if w.lower() in rid.lower():
            return True
    return False


def main() -> None:
    ap = argparse.ArgumentParser(description="按 DOI 批量下载期刊全文")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--out-root", required=True, help="PDF 根目录（按 dir 字段建子目录）")
        p.add_argument("--profile", default=DEFAULT_PROFILE, help="浏览器持久化 profile 目录")
        p.add_argument("--headless", action="store_true", help="无头模式（默认有头）")
        p.add_argument("--cdp", help="接管原生 Chrome，如 http://127.0.0.1:9222（ScienceDirect 必用）")
        p.add_argument("--only", nargs="*", help="只处理这些编号（支持 Na-003 / 3 两种写法）")
        p.add_argument("--doi-prefix", nargs="*", help="只处理这些 DOI 前缀，如 10.1002")
        p.add_argument("--limit", type=int)

    p1 = sub.add_parser("from-xlsx")
    p1.add_argument("--xlsx", required=True)
    p1.add_argument("--sheet", default="")
    common(p1)

    p2 = sub.add_parser("from-json")
    p2.add_argument("--json", required=True)
    common(p2)

    p3 = sub.add_parser("sd-login")
    p3.add_argument("--profile", default=DEFAULT_PROFILE)
    p3.add_argument("--headless", action="store_true")
    p3.add_argument("--cdp", help="接管已启动的原生 Chrome（推荐）")
    p3.add_argument("--institution", default="Peking University",
                    help='机构名，默认 "Peking University"；换学校时传自己的；传 "" 则改为手动选')

    p4 = sub.add_parser("chrome", help="原生启动 Chrome 并开调试端口（绕开自动化指纹）")
    p4.add_argument("--profile", default=DEFAULT_PROFILE)
    p4.add_argument("--port", type=int, default=9222)
    p4.add_argument("--url", default="")
    p4.add_argument("--exe", default="")

    args = ap.parse_args()
    if args.cmd == "chrome":
        cmd_chrome(args)
        return
    if args.cmd == "sd-login":
        asyncio.run(cmd_sd_login(args))
        return

    recs = load_xlsx(args.xlsx, args.sheet) if args.cmd == "from-xlsx" else load_json(args.json)
    if getattr(args, "only", None):
        recs = [r for r in recs if _match_only(r, args.only)]
    if getattr(args, "doi_prefix", None):
        recs = [r for r in recs if str(r["doi"]).startswith(tuple(args.doi_prefix))]
    if getattr(args, "limit", None):
        recs = recs[: args.limit]
    log(f"待处理 {len(recs)} 篇 → {args.out_root}")
    asyncio.run(run_batch(recs, args))


if __name__ == "__main__":
    main()
