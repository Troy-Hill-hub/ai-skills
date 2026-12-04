---
name: zotero-si-import
description: Import local paper PDFs and verified SI PDFs into a Zotero collection with the full text and SI attached to the same item, reuse existing entries, attach SI to entries the user already created or dragged in, report duplicate items for manual cleanup, and verify stored attachments by hash. Use when the user asks to import papers or SI into Zotero, match SI to existing Zotero entries, or clean up after drag-and-drop duplicates.
---

# Zotero 文献与 SI 导入

把本地论文正文 PDF 与已核验 SI PDF 导入指定 Zotero 集合：正文和 SI 挂在**同一条目**下；已有条目只补附件、不重建；重复条目只报告，等用户处理。支持三种起点：

- A. 完整导入：条目尚不存在，创建条目并挂正文 + SI。
- B. 用户先拖入正文、Zotero 提示重复、用户删除重复项后：重新导出，通常只需 `attach_si` 或 `skip_complete`。
- C. 条目已存在（任何来源）：按 DOI 或规范化标题匹配，仅补 SI。

## 前提与边界

- Zotero 桌面版正在运行；目标集合按名称或当前选中确定。用宿主支持的界面自动化（Computer Use、browser-use 等）操作 Zotero；宿主没有自动化能力时，请用户手动打开 Run JavaScript 并粘贴 payload，agent 提供已替换路径的脚本并解读返回值。
- SI 必须已是核验过的 PDF；Word SI 先按 download-literature-si 的规则转换。不把附件上传到在线转换或导入网站。
- 不删除 Zotero 条目或附件，不修改已有附件，不点击同步；重复项只报告。默认存储附件；链接文件仅在用户明确要求时使用。
- 写入只通过 Zotero 的 Run JavaScript 完成；脚本只读写约定状态目录中的 JSON，并导入用户指定的本地文件。

## 1. 导出集合清单

打开 工具 > 开发者 > Run JavaScript，勾选“作为异步函数执行”，把 [zotero-collection-export.js](scripts/zotero-collection-export.js) 中的 `__EXPORT_PATH__` 替换为状态目录中的绝对 JSON 路径后粘贴执行（Ctrl+R）。输出集合名称/ID，以及每个普通条目的 DOI、标题、作者数、所属集合和附件的 title/filename/contentType/path/parentItemID。

## 2. 生成导入计划

```powershell
& $py "$skillDir/scripts/make-zotero-manifest.py" --zotero-export $exportJson --si-project $stateDir --output $manifestJson
# 没有 SI 项目状态时，按文件夹约定配对：
& $py "$skillDir/scripts/make-zotero-manifest.py" --zotero-export $exportJson --folder $paperDir --output $manifestJson
```

- 优先使用 download-literature-si 项目的确认 DOI 与有效输出（含 `shared_path`/`delivery`）；无项目时按 `SI-<正文stem>.pdf` 配对，从前两页提取 DOI 候选并用 Crossref 精确标题确认，无法确认时留空并只按标题匹配。
- 条目匹配先按 DOI，再按规范化标题。附件归属以 SHA-256 相等为准；历史附件字节不同但 PDF 规范化全文指纹相等时记为 `match:text`。
- `action` 取值：`create`、`attach_si`、`skip_complete`、`conflict`、`user_review`。同集合内同 DOI 或同规范化标题多于一个条目即重复组，只写入 `duplicates` 并置 `user_review`，等用户删除/合并后重新导出，不自动删除。
- 新条目元数据来自 SI 项目 Crossref 记录或实时 Crossref；取不到时只保留标题和 DOI，并在报告中说明。

## 3. 执行导入

把 [zotero-import-items.js](scripts/zotero-import-items.js) 中的 `__MANIFEST_PATH__`、`__PROGRESS_PATH__` 替换为绝对路径，在异步模式下执行。脚本只处理 `create` 和 `attach_si`：创建 `journalArticle`、写元数据、`addToCollection`、`saveTx`；正文以“正文 PDF”、SI 以“Supporting Information”为附件标题 `importFromFile`；已存在同标题同文件名的附件会跳过；每条后写进度，可续跑。

## 4. 核验

- 重新运行导出脚本，对照 manifest 检查：条目数、附件 parentItemID、集合归属、存储附件 SHA-256 与本地源一致；历史附件允许文本指纹相等并记录方式。
- 在 Zotero 界面展开至少一个新条目，确认正文和 SI 位于同一条目下，并核对集合计数（计数不刷新时重选集合）。
- 报告新建条目、补齐 SI、跳过、冲突、待用户处理的重复组和附件数；部分成功不能写成全部成功。

## 常见情况

- 用户拖入正文后删除重复项：删除后重新导出再跑计划；不要重建条目。
- 条目无 DOI：按规范化标题匹配；仍不匹配则列入未匹配清单交用户确认，不猜测。
- Zotero 集合计数滞后：重选集合或切换视图后再判断，不当作导入失败。
- 版本差异：先探测 `typeof Zotero.Attachments.importFromFile`；API 缺失时停止并说明，不安装非官方插件绕过。

## 在其他 agent 中使用

1. 复制整个 `zotero-si-import` 文件夹，保留 `SKILL.md`、`scripts/`、`references/`、`agents/` 的相对结构；发布 ZIP 的顶层目录为 `zotero-si-import/`。
2. 支持技能发现的宿主放进其技能目录并重新加载；ChatGPT、WorkBuddy 等没有统一技能目录的宿主，若提供 ZIP 导入则导入完整 ZIP，否则解压后先读 `SKILL.md`。
3. 两个 payload 是纯 Zotero JavaScript，不依赖 Qoder、Node、MCP 或浏览器连接器；`make-zotero-manifest.py` 只需要 Python 3.10+，pypdf 仅用于全文指纹和文件夹模式。
4. 没有 UI 自动化的宿主走“用户粘贴 + agent 解读返回值”路线：agent 给出替换好绝对路径的 payload，用户执行后把返回值贴回；不要让用户运行终端命令代替 Zotero 内部 API。
5. 不假定存在 download-literature-si 项目状态；没有项目时用 `--folder` 模式，或让用户提供正文/SI 文件清单。

## Resources

- [scripts/zotero-collection-export.js](scripts/zotero-collection-export.js)：集合清单导出 payload。
- [scripts/zotero-import-items.js](scripts/zotero-import-items.js)：幂等导入 payload。
- [scripts/make-zotero-manifest.py](scripts/make-zotero-manifest.py)：对账与计划生成。
- [references/zotero-10-notes.md](references/zotero-10-notes.md)：Zotero 10.0.8 实测 API 与 UI 操作要点。
