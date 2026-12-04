let parsed = JSON.parse(await Zotero.File.getContentsAsync('__MANIFEST_PATH__'));
let manifest = parsed.records || parsed;
let progressPath = '__PROGRESS_PATH__';
let c = Zotero.getActiveZoteroPane().getSelectedCollection();
let base = p => p.split(/[\\/]/).pop();
let findAtt = (item, title, path) => item.getAttachments().map(id => Zotero.Items.get(id)).find(a => a.getField('title') === title && a.attachmentFilename === base(path));
let results = [], errors = [];
for (let r of manifest) {
  if (r.action !== 'create' && r.action !== 'attach_si') { results.push({doi: r.doi, action: r.action, skipped: true}); continue; }
  try {
    let item = r.zotero_item_id ? Zotero.Items.get(r.zotero_item_id) : null;
    if (!item) item = c.getChildItems().find(i => i.isRegularItem() && (i.getField('DOI') || '').toLowerCase() === String(r.doi || '').toLowerCase());
    if (!item && r.action === 'attach_si') throw new Error('Target item not found for attach_si');
    if (!item) {
      item = new Zotero.Item('journalArticle'); item.libraryID = c.libraryID;
      item.setField('title', r.title); if (r.doi) item.setField('DOI', r.doi); if (r.url) item.setField('url', r.url);
      for (let f of ['publicationTitle', 'date', 'volume', 'issue', 'pages', 'publisher', 'ISSN']) if (r[f]) item.setField(f, r[f]);
      item.setCreators(r.creators || []); item.addToCollection(c.id); await item.saveTx();
    } else if (!item.inCollection(c.id)) { item.addToCollection(c.id); await item.saveTx(); }
    let mainID = null, siID = null;
    if (r.action === 'create' && r.main) {
      let m = findAtt(item, '正文 PDF', r.main);
      mainID = m ? m.id : (await Zotero.Attachments.importFromFile({file: r.main, parentItemID: item.id, title: '正文 PDF', contentType: 'application/pdf'})).id;
    }
    if (r.si) {
      let s = findAtt(item, 'Supporting Information', r.si);
      siID = s ? s.id : (await Zotero.Attachments.importFromFile({file: r.si, parentItemID: item.id, title: 'Supporting Information', contentType: 'application/pdf'})).id;
    }
    results.push({doi: r.doi, action: r.action, itemID: item.id, mainAttachmentID: mainID, siAttachmentID: siID});
  } catch (e) { errors.push({doi: r.doi, error: String(e)}); }
  await Zotero.File.putContentsAsync(progressPath, JSON.stringify({completed: results.length, errors: errors, results: results}, null, 2));
}
return JSON.stringify({completed: results.length, created: results.filter(x => x.action === 'create').length, attached: results.filter(x => x.action === 'attach_si').length, errors: errors});
