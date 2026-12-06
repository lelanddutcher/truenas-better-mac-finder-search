#!/usr/bin/env python3
"""Ranking/fields check: sends Samba's exact Elasticsearch query shape to two indexes and compares the first page.
Usage: rank_check.py OLD_INDEX NEW_INDEX SHARE_ROOT term [term ...]"""
import json, os, sys, urllib.request
ES = os.environ.get('FS_ES', 'http://127.0.0.1:9200')


def es(m, p, b=None):
    r = urllib.request.Request(ES + p, method=m, data=json.dumps(b).encode() if b is not None else None,
                               headers={'Content-Type': 'application/json'})
    try:
        return json.loads(urllib.request.urlopen(r).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def samba(index, q, fields, prefix, size=50):
    body = {'from': 0, 'size': size, '_source': ['path.real'], 'query': {'bool': {
        'filter': [{'prefix': {'path.real': prefix}}], 'must': [{'query_string': {'query': q, 'fields': fields}}]}}}
    r = es('POST', f'/{index}/_search', body)
    return [h['_source']['path']['real'] for h in r['hits']['hits']], r['hits']['total']['value']


old, new, root = sys.argv[1], sys.argv[2], sys.argv[3].rstrip('/') + '/'
F1 = ['file.filename', 'file.filename.fulltext']
F2 = F1 + ['file.filename.chunks']
for term in sys.argv[4:]:
    for idx, F in ((old, F1), (new, F2)):
        hits, total = samba(idx, term, F, root)
        dirs = sum(os.path.isdir(h) for h in hits)
        exact = sum(os.path.basename(h).lower() == term.rstrip('*').lower() for h in hits)
        first = os.path.relpath(hits[0], root) if hits else None
        print(f'{term:14s} {idx:14s} total={total:6d} folders_in_first_50={dirs:2d} exact_in_first_50={exact:2d} first={first}')
print('--- kind / size / date on', new)
for q in ['file.content_type:video\\/*', 'file.content_type:image\\/*', 'file.content_type:text\\/directory',
          'file.filesize:>1000000000', 'file.last_modified:[2026-12-01 TO *]']:
    hits, total = samba(new, q, F2, root, size=3)
    print(f'{q:40s} total={total:7d}  e.g. {os.path.basename(hits[0]) if hits else None}')
