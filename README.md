# AI Skills

用于文献全文、Supporting Information（SI）下载、核验、归档，以及导入 Zotero 的三个技能。

| Skill | 功能 | 入口 | 安装包 |
| --- | --- | --- | --- |
| `download-literature-si` | 为本地论文查找、下载并核验对应 SI，支持批量、续跑、Word 转 PDF 交付和审计记录 | [SKILL.md](download-literature-si/SKILL.md) | [ZIP](packages/download-literature-si.zip) |
| `paper-download-fulltext` | 在具备合法机构访问权限的环境中，按 DOI 或 Excel 清单下载论文全文 | [SKILL.md](paper-download-fulltext/SKILL.md) | [ZIP](packages/paper-download-fulltext.zip) |
| `zotero-si-import` | 把本地正文和已核验 SI 导入 Zotero 同一条目，复用已有条目，重复项只报告不代删 | [SKILL.md](zotero-si-import/SKILL.md) | [ZIP](packages/zotero-si-import.zip) |

## 使用

将所需技能的整个目录复制到所用 AI 工具的技能目录，保留 `SKILL.md`、`scripts/`、`references/`、`agents/` 等相对路径，再阅读对应入口文件。也可以下载 ZIP 后解压安装。每个技能的 `agents/openai.yaml` 提供显示名与默认提示词，供支持接口描述的宿主使用。

`download-literature-si` 的 Python 依赖见其 `scripts/requirements.txt`；附带 PowerShell 浏览器启动器和 Word 转 PDF 脚本适用于 Windows。`paper-download-fulltext` 依赖 Python、Playwright、pypdf、openpyxl，并主要面向 Windows / Chrome 和机构访问环境（CARSI / Shibboleth 等），其他机器需调整路径与访问配置。`zotero-si-import` 只需 Python 3.10+（pypdf 仅用于全文指纹）和运行中的 Zotero 桌面版；两个 payload 为纯 Zotero JavaScript，不依赖特定 agent 宿主。

登录由使用者本人完成。技能不提供订阅权限，也不包含账号、认证令牌、浏览器会话或论文全文。公开版本将本机用户名路径、机构名称和具体校园网络地址替换为占位说明；出版商流程和案例记录具有时间与环境限制，使用前应确认当前环境。
