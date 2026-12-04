# Zotero 10.0.8 实测要点

2026-12-05 在 Windows、Zotero 10.0.8 的某个目标集合实测；其他版本需重新探测。

- Run JavaScript 入口：工具 > 开发者 > Run JavaScript；独立窗口标题“执行 JavaScript”。勾选“作为异步函数执行”后才能使用 `await` 和 `return`；Ctrl+R 执行；结果在右侧“返回值/结果”窗格。
- `Zotero.Items.addFromIdentifiers` 在 10.0.8 为 `undefined`；用 `new Zotero.Item('journalArticle')` + `setField`/`setCreators`/`addToCollection`/`saveTx` 手工建条目，元数据用 Crossref API 预取。
- `Zotero.Attachments.importFromFile({file, parentItemID, title, contentType})` 把文件复制到 Zotero storage 并返回附件对象；`linkFromFile` 才是链接文件。`file` 可传 Windows 绝对路径字符串。
- 附件识别字段：`attachmentFilename`、`getField('title')`、`attachmentContentType`、`getFilePathAsync()`、`parentItemID`。幂等导入用“标题 + 文件名”判断已存在。
- 集合清单：`Zotero.getActiveZoteroPane().getSelectedCollection()`、`getChildItems()`、`item.getCollections()`、`item.inCollection(id)`。
- 脚本批量写入后，左侧集合计数可能滞后；重选集合或切换视图即刷新，不要据此判断导入失败。
- 重复条目虚拟集合中文名为“重复条目”。技能只报告重复，不代删；用户删除后重新导出再继续。
- Computer Use 操作 Zotero：主菜单项可用 accessibility 索引点击；弹出的子菜单是独立窗口，需用该窗口截图坐标点击；Run JavaScript 编辑器先点击代码区建立焦点，Ctrl+A 全选后输入新脚本。其他 UI 自动化宿主按同样原则：先观察再动作，动作后重新观察。
- 没有 UI 自动化的宿主：请用户手动打开 工具 > 开发者 > Run JavaScript，粘贴 agent 替换好路径的 payload 并执行，再把“返回值”窗格内容贴回；payload 只读写约定 JSON 和本地文件，不需要用户运行终端命令。
- 不要点击“与 zotero.org 同步”，除非用户明确要求。
