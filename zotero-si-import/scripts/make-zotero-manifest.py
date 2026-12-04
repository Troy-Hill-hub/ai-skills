"""Reconcile local paper/SI PDFs against an exported Zotero collection and emit an import manifest.
Run: python make-zotero-manifest.py --zotero-export <json> (--si-project <state> | --folder <dir>) --output <json>
"""
import argparse, hashlib, json, re, unicodedata, urllib.parse, urllib.request
from pathlib import Path

DOI = re.compile(r'10\.\d{4,9}/[-A-Z0-9._;()/:]+', re.I)

def norm(x):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(x or '')).casefold() if c.isalnum())

def clean_doi(x):
    x = urllib.parse.unquote(str(x or '')).strip().lower()
    x = re.sub(r'^https?://(?:dx\.)?doi\.org/', '', x).rstrip('.,;')
    while x.endswith(')') and x.count(')') > x.count('('):
        x = x[:-1]
    return x

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def pdf_fingerprint(path):
    from pypdf import PdfReader
    doc = PdfReader(path)
    text = ''.join(p.extract_text() or '' for p in doc.pages)
    return len(doc.pages), hashlib.sha256(norm(text).encode()).hexdigest()

def crossref(doi):
    url = 'https://api.crossref.org/works/' + urllib.parse.quote(doi, safe='/')
    request = urllib.request.Request(url, headers={'User-Agent': 'Zotero-SI-Import/1.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=20) as res:
        m = json.load(res)['message']
    clean = lambda x: re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', str(x or ''))).strip()
    parts = (m.get('issued', {}) or {}).get('date-parts', [[]])[0]
    creators = []
    for a in m.get('author', []):
        if a.get('family'):
            creators.append({'firstName': a.get('given', ''), 'lastName': a['family'], 'creatorType': 'author'})
        elif a.get('name'):
            creators.append({'name': a['name'], 'creatorType': 'author', 'fieldMode': 1})
    return {'title': clean(m.get('title', [''])[0]), 'creators': creators,
            'publicationTitle': clean((m.get('container-title') or [''])[0]),
            'date': '-'.join(f'{v:02d}' if i else str(v) for i, v in enumerate(parts)) if parts else '',
            'volume': m.get('volume', ''), 'issue': m.get('issue', ''), 'pages': m.get('page', ''),
            'publisher': m.get('publisher', ''), 'ISSN': ', '.join(m.get('ISSN', [])),
            'url': 'https://doi.org/' + doi}

def output_path(output):
    return output.get('shared_path') or output.get('delivery', {}).get('path', output['path'])

def local_records(args):
    records = []
    if args.si_project:
        state = Path(args.si_project)
        p = json.loads((state / 'project.json').read_text(encoding='utf-8'))
        root = Path(p['root'])
        groups = {}
        for paper in p['papers']:
            groups.setdefault(paper['doi'].lower(), []).append(paper)
        for doi, papers in groups.items():
            canonical = sorted(papers, key=lambda x: x['id'])[-1]
            si = None
            for job in p['jobs']:
                for output in job['outputs']:
                    if job['role'] == 'main' and output['paper_id'] == canonical['id']:
                        si = output_path(output)
            records.append({'doi': doi, 'title': canonical['title'].replace('\n', ' '),
                            'main': str((root / canonical['relative_path']).resolve()), 'si': str(Path(si).resolve()) if si else '',
                            'crossref': canonical.get('crossref') or {}})
    else:
        root = Path(args.folder).resolve()
        for main in sorted(f for f in root.iterdir() if f.suffix.lower() == '.pdf' and not f.name.lower().startswith(('si-', 'si_'))):
            si = root / ('SI-' + main.stem + '.pdf')
            from pypdf import PdfReader
            doc = PdfReader(main)
            text = '\n'.join(p.extract_text() or '' for p in doc.pages[:2])
            candidates = list(dict.fromkeys(clean_doi(x) for x in DOI.findall(text)))
            embedded = [clean_doi(u) for u in re.findall(r'https?://(?:dx\.)?doi\.org/(\S+?)[\s"<>)]', text)]
            doi = candidates[0] if len(candidates) == 1 else next((x for x in candidates if x in embedded), '')
            records.append({'doi': doi, 'title': str((doc.metadata or {}).get('/Title') or main.stem).replace('\n', ' '),
                            'main': str(main), 'si': str(si) if si.is_file() else '', 'crossref': {},
                            'doi_unconfirmed': not doi})
    return records

def attachment_matches(att, local):
    stored = Path(att['path'])
    if not local or not stored.is_file() or not Path(local).is_file():
        return None
    if digest(stored) == digest(local):
        return 'sha256'
    if stored.suffix.lower() == '.pdf' and Path(local).suffix.lower() == '.pdf' and pdf_fingerprint(stored) == pdf_fingerprint(local):
        return 'text'
    return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--zotero-export', required=True)
    ap.add_argument('--si-project')
    ap.add_argument('--folder')
    ap.add_argument('--output', required=True)
    a = ap.parse_args()
    if bool(a.si_project) == bool(a.folder):
        raise SystemExit('Supply exactly one of --si-project or --folder')
    export = json.loads(Path(a.zotero_export).read_text(encoding='utf-8'))
    items = export.get('items') or export.get('rows') or []
    by_doi, by_title = {}, {}
    for item in items:
        if item.get('doi'):
            by_doi.setdefault(clean_doi(item['doi']), []).append(item)
        by_title.setdefault(norm(item.get('title')), []).append(item)
    duplicates = []
    for key, group in sorted(by_doi.items()):
        if len(group) > 1:
            duplicates.append({'kind': 'doi', 'key': key, 'item_ids': [x['id'] for x in group]})
    for key, group in sorted(by_title.items()):
        if key and len(group) > 1 and not any(d['kind'] == 'doi' and {x['id'] for x in group} <= {y['id'] for y in by_doi.get(d['key'], [])} for d in duplicates):
            duplicates.append({'kind': 'title', 'key': key[:80], 'item_ids': [x['id'] for x in group]})
    dup_items = {i for d in duplicates for i in d['item_ids']}
    records, summary = [], {'create': 0, 'attach_si': 0, 'skip_complete': 0, 'conflict': 0, 'user_review': 0}
    for rec in local_records(a):
        doi = clean_doi(rec['doi'])
        group = by_doi.get(doi) or (by_title.get(norm(rec['title'])) if rec['title'] else None)
        item = group[0] if group and len(group) == 1 else None
        meta = rec.get('crossref') or {}
        if not meta.get('title') and doi:
            try:
                meta = crossref(doi)
            except Exception as e:
                meta = {'title': rec['title'], 'metadata_error': str(e)}
        row = {'doi': doi, 'title': (meta.get('title') or rec['title'] or '').strip(), 'creators': meta.get('creators', []),
               'publicationTitle': meta.get('publicationTitle', ''), 'date': meta.get('date', ''), 'volume': meta.get('volume', ''),
               'issue': meta.get('issue', ''), 'pages': meta.get('pages', ''), 'publisher': meta.get('publisher', ''),
               'ISSN': meta.get('ISSN', ''), 'url': meta.get('url') or ('https://doi.org/' + doi if doi else ''),
               'main': rec['main'], 'main_sha256': digest(rec['main']), 'si': rec['si'],
               'si_sha256': digest(rec['si']) if rec['si'] else '', 'zotero_item_id': item['id'] if item else None,
               'match': None, 'action': 'create'}
        if group and len(group) > 1 or (item and item['id'] in dup_items):
            row['action'] = 'user_review'
        elif item:
            mains = [attachment_matches(x, rec['main']) for x in item['attachments']]
            main_match = next((m for m in mains if m), None)
            sis = [attachment_matches(x, rec['si']) for x in item['attachments']] if rec['si'] else ['absent']
            si_match = next((m for m in sis if m), None)
            row['match'] = {'main': main_match, 'si': si_match}
            if not main_match:
                row['action'] = 'conflict'
            elif rec['si'] and not si_match:
                row['action'] = 'attach_si'
            else:
                row['action'] = 'skip_complete'
        summary[row['action']] += 1
        records.append(row)
    payload = {'records': records, 'duplicates': duplicates,
               'summary': {**summary, 'local_papers': len(records), 'zotero_items': len(items)}}
    Path(a.output).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(payload['summary'] | {'duplicates': len(duplicates), 'output': str(Path(a.output).resolve())}, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
