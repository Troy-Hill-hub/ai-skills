# 出版商下载策略与失败特征（本机实测，2026-12 修订）

## 一、网络前提

机构 IP 只解决“订阅权限”，解决不了“反爬”——Cloudflare 拦截与权限是两回事，必须分开判断。
把这两件事混成一句“没权限”，就会在验证码上反复浪费几个小时。

本机的出口 IP、代理、profile 等具体值见 [environment.md](environment.md)，以 `selftest.py` 输出为准，不要照抄文档里的示例。

## 二、各出版商

### Wiley（10.1002）
- 直连：`https://onlinelibrary.wiley.com/doi/pdfdirect/{doi}?download=true`
- 会 302 到 `advanced.onlinelibrary.wiley.com` 等子域，正常。
- 实测 42 篇一次跑通，间隔 4–8 秒即可；不需要 landing 页。
- 失败特征：`403 text/html`（curl 或 `ctx.request` 直发）；浏览器导航不受影响。

### RSC（10.1039）
- 直连：`https://pubs.rsc.org/en/content/articlepdf/{年}/{刊代码}/{doi后缀}`
  例：`10.1039/d5ee03213j` → `/articlepdf/2025/ee/d5ee03213j`，会 301 到正式地址。
- 之后走 `SilentOIDCLogin`，靠 IP 自动完成机构认证，页面会显示你所属机构的图书馆横幅。
- 落地页首次加载要 6–9 秒（SSO 往返），等太短会抓不到 PDF 链接。
- 实测 6/6 成功。

### Nature / Springer（10.1038）
- `https://link.springer.com/content/pdf/{doi}.pdf`（备用 `https://www.nature.com/articles/{后缀}.pdf`）
- 元数据里 `/doi`、`/Subject` 字段可直接核对，适合做正确性校验。

### Science / AAAS（10.1126）
- `https://www.science.org/doi/pdf/{doi}?download=true`
- Cloudflare 会给 “Performing security verification”，等待上限必须 ≥ 90 秒，偶尔才放行；短超时会误判失败。
- 兜底：Science Advances 全 OA，走 Europe PMC。
  - 查 PMCID：Europe PMC REST `search?query=DOI:"<doi>"&format=json&resultType=core`（`hasPDF=Y`）
  - 下载：`https://pmc.ncbi.nlm.nih.gov/articles/{PMCID}/pdf/`（`www.ncbi.nlm.nih.gov/pmc/...` 与 `europepmc.org/articles/{PMCID}?pdf=render` 都不稳）
  - 注意：该 API 用 curl 请求会 503/被拦，要在**浏览器上下文里 `fetch`** 才行。

### ACS（10.1021）
- `https://pubs.acs.org/doi/pdf/{doi}?download=true`，Cloudflare 同样存在，靠浏览器导航 + 较长等待。

### Elsevier / ScienceDirect（10.1016）——最麻烦
- **两道理独立门槛**：机构会话（权益）+ Cloudflare 指纹（反爬）。只过第一道的典型症状是
  “登录明明成功、`Brought to you by` 也出现了，文章页还是一直弹 Are you a robot”。
- **必须用原生 Chrome**（`fetch_papers.py chrome` + `--cdp`），不要用 Playwright launch，
  原因见第四节。
- **不要**误选非本机构的入口（Elsevier 会记住机构名，其权益/流程不同）。
- 正确姿势：机构登录页选**你的学校**，经该校 CARSI/Shibboleth 身份页用学号+密码登录。
  登录成功后文章页顶部出现 `Brought to you by: Peking University`。
- 自动化入口：`https://www.sciencedirect.com/user/institution/login?targetURL=%2F`
  点「取消」→ 在 `input[type=text]` 填 `Peking` → 点 `text=Peking University` → 人工登录（脚本只轮询等结果，不碰密码）。
- 登录态存在持久化 profile 里，可复用数天；过期重跑 `sd-login` 即可。
- **下载入口是 `<文章页>/pdfft`，不是「View PDF」按钮**。2026-12 实测：
  `a:has-text('View PDF')` 匹配到的是无 `href` 的 `<button>`，`click()` 不产生任何 download 事件，
  这也是旧版脚本“登录正常但一篇都下不来”的直接原因。
  - PII 从 Crossref 取：`api.crossref.org/works/{doi}` 的 `alternative-id`（S 开头）。
  - 导航 `https://www.sciencedirect.com/science/article/pii/{PII}/pdfft`，
    **不要**加 `?isDTMRedir=true`（会一直挂到超时）。
  - 需要让 Chrome 把 PDF 当下载处理：profile 的 `Default/Preferences` 里
    `plugins.always_open_pdf_externally = true`（`chrome` 子命令已自动写）。
- **cf 挑战的新形态**：`/pdfft` 被拦时会 302 到 `.../pdfft?crasolve=1&r=...`，再跳
  `pdf.sciencedirectassets.com/craft/capi/cfts/init`，标题 `Security verification`，
  内嵌 `challenges.cloudflare.com` 的 iframe。脚本据此直接返回 `cf-challenge`。
  处理：在**同一个原生窗口**里手动过一次，该实例后续请求即恢复；换实例又可能重来。
- **限流**：`/pdfft` 端点密集请求会返回 HTTP 429，页面文案仍是
  “There was a problem providing the content you requested”，极易误判成“没权限/封 IP”。
  判别方法：把响应存下来看文件头，是 `<!doctype html>`（约 52KB）而不是 `%PDF`。
  触发后要冷却 **15–30 分钟以上**，继续重试只会延长封禁。正常节奏 25–40 秒/篇。
- 无效的绕行手段（都试过，别浪费时间）：`ctx.request.get` 直取 pdfft（403）；签名 CDN
  `pdf.sciencedirectassets.com/...main.pdf`（curl 403，浏览器内也被 CF 判为脚本）；
  `europepmc` CDP `Network.getResponseBody`（PDF 插件文档拿不到 body）；
  给 `<a>` 加 `download` 属性再 click（会把 52KB 的 HTML 中间页当 PDF 存下来）；
  手机 UA、referer 链、`linkinghub.elsevier.com` 入口（同样拦截）。

### sciopen / 清华大学出版社（10.26599，Nano Research 等）
- PDF 不是静态地址，`https://www.sciopen.com/local/article_pdf/{DOI}.pdf` 直连拿不到。
- 正确流程：打开文章页 → 进 PDF 预览页 → **再点右上角 `Download PDF`** 才起下载。
  只点第一次会停在预览器里，看起来“没反应”。
- 脚本的 `click_pdf()` 兜底会处理这类二次点击，最多跨 3 层标签。

### Springer 期刊（10.1007）
- 与 10.1038 同一个 CDN：`https://link.springer.com/content/pdf/{doi}.pdf`。
- 旧版 `publisher_urls()` 只映射了 `10.1038`，导致 Rare Met.（`10.1007/s12598-*`）、
  Sci. China Chem.（`10.1007/s11426-*`）落进“未知出版商”分支、报 `no-pdf`——不是权限问题。


## 三、通病与对策

| 现象 | 原因 | 对策 |
|---|---|---|
| `403 text/html` 5–6KB | Cloudflare 拦非浏览器客户端 | 一律用 Chromium 页面导航，禁用 curl / `ctx.request` |
| 文件正好 262144 字节 | 响应流被截断（response 分支） | 优先 `page.on("download")`，并用 pypdf 校验页数 |
| 文件是 `<!doctype html>` 开头 | 拿到的是错误页/挑战页/429 页 | 落盘前对比 `%PDF` 魔数 + 页数 ≥ 2 |
| `Page.goto: Download is starting` | 导航触发下载，属正常 | try/except 吞掉，用 download 事件取文件 |
| `expect_page` 报 AttributeError | 异步 API 叫 `expect_popup` | 用 `page.expect_popup()` |
| Chrome 启动即 “Target closed” / 在已有会话中打开 | profile 被上次残留进程占用 | 先 `taskkill /F /IM chrome.exe` |
| Turnstile 一直 “Verifying…” | 浏览器的“环境分”不够（Playwright launch 造成） | **改用原生 `chrome` + `--cdp`**；仅换 `channel="chrome"` 不够 |
| 登录成功但文章页仍弹 `Are you a robot` | 同上，验证码与会话是两码事 | 同上；不要重跑登录 |
| `/pdfft` 跳到 `?crasolve=1`、标题 `Security verification` | 该实例 cf_clearance 失效或 IP 被限流 | 在这个原生窗口手动过一次；一次就够 |
| 脚本一跑完 Chrome 就关了 / 用户点几下窗口消失 | 进程被脚本或后台任务带走 | 用 `chrome` 子命令（DETACHED_PROCESS 独立进程），不要在脚本里 `launch` |
| 点“View PDF”没反应、无下载 | 该控件是无 `href` 的 button | 导航 `<文章页>/pdfft` |
| sciopen 打开只有预览、找不到下载 | PDF 入口在预览页右上角 | 再点一次 `Download PDF`（脚本 `click_pdf` 已处理） |
| Chrome 136+ 默认 profile 开不了调试端口 | 安全限制 | 用独立 `--user-data-dir`，别用用户默认 `User Data` |


## 四、验证码：为什么点了没用，怎么才能真正过

现象：在 Playwright 启动的有头 Chrome 里，ScienceDirect 显示 Turnstile 挑战；用户点了"我不是机器人"，
要么一直 “Verifying…”，要么验证通过后页面又刷回挑战，循环不跳转；而同一个用户用自己的 Chrome 打开同一链接，点一次就正常跳转。

**先给结论（2026-12 实测推翻了旧文档的“只剩两条路”）**：把浏览器启动方式换掉即可。
用 `chrome.exe --remote-debugging-port=9222 --user-data-dir=<profile>` **原生启动**，
Playwright 再用 `connect_over_cdp` 接管——此时 `navigator.webdriver` 为 false、无 Runtime 注入、
启动参数与日常 Chrome 无差别，ScienceDirect 一批 15 篇一次跑通，全程没出现过挑战。
**真正致命的是“由 Playwright 来 launch”，不是“用 CDP 控制页面”。**

机制上的解释（Cloudflare Turnstile 的评分模型）：

1. **评分看环境，不只看点击**。Turnstile 先给"浏览器 + 网络 + 行为"打信任分，分数不够才给出交互挑战；
   交互通过但环境分仍不达标时，服务端不签发有效 token，前端只能重新挑战 —— 表现就是"点了没反应/反复验证"。
2. **CDP 驱动的浏览器天然扣分**。Playwright 通过 DevTools 协议控制页面，`navigator.webdriver`、
   Runtime 注入痕迹、缺失的插件与 MIME 列表、异常窗口尺寸/GPU 信息、`--disable-blink-features=AutomationControlled`
   这类参数，都是可识别的自动化特征。
3. **全新 profile 没有历史**。脚本用的是新建 profile：无 cookie 史、无访问记录、无登录态；
   用户日常 Chrome 有长期历史和扩展，评分天然高。
4. **cf_clearance 与指纹绑定**。挑战通过后下发的 clearance cookie 绑定 (IP, UA, 指纹)。脚本里每次
   launch 注入的 UA、`add_init_script` 改写的属性会让后续请求的指纹与验证瞬间不一致，cookie 被判失效 → 重新挑战。
5. **反复重试会加重惩罚**。同一 URL 被连续命中（我们调试时就是这样），会从"给个挑战"升级为更严格的验证甚至 429，
   于是"点完不跳转"的概率更高。

推论（已写入 SKILL.md 的硬约束）：

- **在 Playwright 启动的窗口里点验证码基本无效**，别浪费用户时间：环境分不够时服务端不签发有效
  token，前端只能重新挑战，表现就是“点了没反应”。
- **正解是换启动方式，不是换登录方式**：原生 `chrome` + `--cdp` 接管。第 2 条列的那些扣分项
  （`navigator.webdriver`、注入痕迹、`--disable-blink-features=AutomationControlled`）
  全部来自 Playwright 的启动流程，原生启动时它们根本不存在。
- **登录仍要走你机构的 CARSI/Shibboleth**：机构会话与反爬指纹是两件独立的事，缺一不可。
- **原生实例第一次也可能遇到挑战**（`?crasolve=1` → `Security verification`）：这是
  cf_clearance 与该实例/IP 绑定、或 IP 已被限流，不代表方案失效。在该窗口手动过一次即恢复；
  不要在多个实例之间来回点，会互相作废 cookie，还加重惩罚。
- 复制用户 Chrome profile 也没用：Chrome 136+ 禁止默认 user-data-dir 开调试端口；即便只拷 cookie，
  指纹（TLS/GPU/历史）并不会随之迁移，Cloudflare 仍判为新环境。

注：以上是依据现象与机制的反推，未做严格对照实验；若某天脚本浏览器能一次通过验证码，说明环境分够了，属正常特例。

## 五、命名与归档约定

```
<根目录>/<主研究方向>/<编号>_<年份>_<标题前 116 字符>.pdf
例：文献分类根目录/某子目录/AFNa-008_2026_论文标题....pdf
```
标题里的 `/:*?"<>|` 替换成空格，连续空白折叠，末尾不保留空格。
