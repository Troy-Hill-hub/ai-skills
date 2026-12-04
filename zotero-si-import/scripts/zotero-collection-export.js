let c = Zotero.getActiveZoteroPane().getSelectedCollection();
let rows = [];
for (let item of c.getChildItems()) {
  if (!item.isRegularItem()) continue;
  let atts = [];
  for (let id of item.getAttachments()) {
    let a = Zotero.Items.get(id);
    atts.push({id: id, parentItemID: a.parentItemID, title: a.getField('title'), filename: a.attachmentFilename, contentType: a.attachmentContentType, path: await a.getFilePathAsync()});
  }
  rows.push({id: item.id, key: item.key, doi: item.getField('DOI'), title: item.getField('title'), creators: item.getCreators().length, collections: item.getCollections(), attachments: atts});
}
let report = {collection: c.name, collectionID: c.id, libraryID: c.libraryID, exportedAt: Date.now(), items: rows};
await Zotero.File.putContentsAsync('__EXPORT_PATH__', JSON.stringify(report, null, 2));
return JSON.stringify({collection: report.collection, collectionID: report.collectionID, items: rows.length, attachments: rows.reduce((n, x) => n + x.attachments.length, 0)});
