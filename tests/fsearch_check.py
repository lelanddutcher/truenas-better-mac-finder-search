#!/usr/bin/env python3
"""finder-search check: proves the Spotlight index is complete, fresh and answers like Finder expects.

Runs on the TrueNAS host as root (stdlib only). Layers:
  1 coverage   every file on disk has a document in the index (and nothing extra)
  2 freshness  a probe file is findable after create, rename and delete (needs --write)
  3 samba      sampled real files are found through Samba's Spotlight service (mdsearch),
               by exact name and by a Finder-style word-prefix query; latency recorded
Writes a JSON and a Markdown report.
"""
import argparse, datetime, hashlib, json, os, random, re, statistics, subprocess, sys, time, unicodedata, urllib.request

ES = os.environ.get('FS_ES', 'http://127.0.0.1:9200')
SAMBA = os.environ.get('FS_SAMBA_CONTAINER', 'ix-finder-search-samba-test-1')
FS_HOME = os.environ.get('FS_HOME', '/mnt/POOL/Apps/finder-search')
# p95_ms: mdsearch adds a fixed ~1 s wait of its own, so server latency is judged on the Mac (mac_check.py).
BARS = {'coverage_pct': 99.9, 'exact_recall_pct': 100.0, 'prefix_recall_pct': 99.0,
        'fresh_seconds': 60.0, 'p95_ms': 2000.0}


def es(method, path, body=None):
    req = urllib.request.Request(ES + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read() or b'{}')


def doc_id(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def load_exclusions(cfg):
    out, grab = [], False
    for line in open(cfg):
        if line.strip().startswith('partial_paths:'):
            grab = True; continue
        if grab:
            m = re.match(r'\s+- "(.*)"\s*$', line)
            if m: out.append(m.group(1).encode())
            elif line.strip() and not line.strip().startswith('#'): grab = False
    return out


def walk(root: bytes, excl):
    """All paths below root (files and dirs), raw bytes, same rules as the indexer."""
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            if any(e in p for e in excl):
                continue
            yield p, n


def index_ids(prefix: str):
    ids = set()
    r = es('POST', '/files-*/_search?scroll=2m', {'size': 10000, '_source': False,
                                                 'query': {'prefix': {'path.real': prefix.rstrip('/') + '/'}}})
    while r['hits']['hits']:
        ids.update(h['_id'] for h in r['hits']['hits'])
        r = es('POST', '/_search/scroll', {'scroll': '2m', 'scroll_id': r['_scroll_id']})
    return ids


SMB_AS = None  # set by --smb-user (fsadmin for the NFSv4-ACL shares on the test server)


def mdsearch(share, query, path=None):
    args = ['docker', 'exec', SAMBA, 'sh', '-c',
            'mdsearch -U "${4:-$SMB_USER}%$SMB_PASS" ${3:+--path="$3"} localhost "$1" "$2"', '_', share, query,
            path or '', SMB_AS or '']
    t = time.monotonic()
    p = subprocess.run(args, capture_output=True, timeout=120)
    ms = (time.monotonic() - t) * 1000
    lines = [unicodedata.normalize('NFC', l) for l in p.stdout.decode('utf-8', 'replace').splitlines() if l.strip()]
    return lines, ms, p.returncode, p.stderr.decode('utf-8', 'replace')[-300:]


def q_escape_ok(name: str) -> bool:
    return '"' not in name and '\\' not in name and '*' not in name


def category(rel: str, name: str):
    c = []
    if ' ' in name: c.append('space')
    if name.count('.') > 1: c.append('multi-dot')
    if any(ord(ch) > 127 for ch in name): c.append('non-ascii')
    if '�' in name: c.append('invalid-utf8')
    if rel.count('/') >= 8: c.append('deep')
    if '.' not in name: c.append('no-extension')
    return c or ['plain']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--share', required=True, help='name:/real/path')
    ap.add_argument('--config', default=os.path.join(FS_HOME, 'config/indexer-fast.yml'))
    ap.add_argument('--samples', type=int, default=300)
    ap.add_argument('--max-results', type=int, default=50,
                    help='mdsearch stops after its first batch (~50); a result count at or above this counts as capped')
    ap.add_argument('--write', action='store_true', help='run the freshness probe (writes one small file)')
    ap.add_argument('--report-dir', default=os.path.join(FS_HOME, 'reports'))
    ap.add_argument('--seed', type=int, default=None)
    ap.add_argument('--smb-user', default=None, help='search as this test account instead of SMB_USER')
    ap.add_argument('--no-coverage', action='store_true',
                    help='skip the disk walk (heavy on HDD pools); sample files from the index instead')
    a = ap.parse_args()
    global SMB_AS
    SMB_AS = a.smb_user
    share, root = a.share.split(':', 1)
    rnd = random.Random(a.seed)
    rep = {'share': share, 'root': root, 'started': datetime.datetime.utcnow().isoformat() + 'Z', 'bars': BARS}

    # Layer 1: coverage
    t = time.time()
    if a.no_coverage:
        r = es('POST', '/files-*/_search', {'size': a.samples, '_source': ['path.real'], 'query': {'function_score': {
            'query': {'prefix': {'path.real': root.rstrip('/') + '/'}},
            'random_score': {'seed': a.seed or 0, 'field': '_seq_no'}}}})
        sample_pool = [h['_source']['path']['real'].encode('utf-8', 'surrogateescape') for h in r['hits']['hits']]
        sample_pool = [x for x in sample_pool if os.path.lexists(x)]
        rep['coverage'] = None
        cov = None
    if not a.no_coverage:
        excl = load_exclusions(a.config)
        disk, sample_pool = {}, []
        for raw, n in walk(root.encode(), excl):
            disk[doc_id(raw)] = raw
            if len(sample_pool) < 200000 or rnd.random() < 0.05:
                sample_pool.append(raw)
        idx = index_ids(root)
        missing = [disk[i] for i in disk.keys() - idx]
        extra = len(idx - disk.keys())
        cov = 100.0 * (len(disk) - len(missing)) / max(1, len(disk))
        rep['coverage'] = {'on_disk': len(disk), 'in_index': len(idx), 'missing': len(missing), 'extra': extra,
                           'coverage_pct': round(cov, 4), 'seconds': round(time.time() - t, 1),
                           'missing_sample': [m.decode('utf-8', 'replace') for m in missing[:15]]}
        print('coverage', json.dumps({k: v for k, v in rep['coverage'].items() if k != 'missing_sample'}), flush=True)

    # Layer 3: Samba answers
    picks = rnd.sample(sample_pool, min(a.samples, len(sample_pool)))
    rows = []
    for raw in picks:
        rel = unicodedata.normalize('NFC', os.path.relpath(raw, root.encode()).decode('utf-8', 'replace'))
        name = os.path.basename(rel)
        if not q_escape_ok(name):
            rows.append({'rel': rel, 'skipped': 'quote-or-backslash'}); continue
        row = {'rel': rel, 'cat': category(rel, name)}
        res, ms, rc, err = mdsearch(share, f'kMDItemFSName=="{name}"')
        row['exact_ms'] = round(ms)
        row['exact_n'] = len(res)
        row['exact_found'] = rel in res
        if not row['exact_found'] and len(res) >= a.max_results:
            sub, _, _, _ = mdsearch(share, f'kMDItemFSName=="{name}"', path=os.path.dirname(rel) or None)
            row['exact_truncated'] = True
            row['exact_found_scoped'] = rel in sub
        toks = re.findall(r'[A-Za-z0-9]{3,}', name)
        if toks:
            tok = max(toks, key=len)
            res2, ms2, _, _ = mdsearch(share, f'*=="{tok}*"cdw')
            row.update(prefix_term=tok, prefix_ms=round(ms2), prefix_n=len(res2), prefix_found=rel in res2,
                       prefix_truncated=len(res2) >= a.max_results and rel not in res2)
        if rc != 0: row['error'] = err
        rows.append(row)
    done = [r for r in rows if 'skipped' not in r]
    ex_ok = [r for r in done if r['exact_found'] or r.get('exact_found_scoped')]
    pre = [r for r in done if 'prefix_found' in r and not r['prefix_truncated']]
    lat = sorted([r['exact_ms'] for r in done] + [r['prefix_ms'] for r in done if 'prefix_ms' in r])
    cats = {}
    for r in done:
        for c in r['cat']:
            d = cats.setdefault(c, [0, 0]); d[0] += 1; d[1] += bool(r['exact_found'] or r.get('exact_found_scoped'))
    rep['samba'] = {
        'queries': len(done), 'skipped': len(rows) - len(done),
        'exact_recall_pct': round(100.0 * len(ex_ok) / max(1, len(done)), 2),
        'exact_truncated': sum(1 for r in done if r.get('exact_truncated')),
        'prefix_recall_pct': round(100.0 * sum(r['prefix_found'] for r in pre) / max(1, len(pre)), 2),
        'prefix_truncated': sum(1 for r in done if r.get('prefix_truncated')),
        'p50_ms': round(statistics.median(lat)) if lat else None,
        'p95_ms': lat[int(len(lat) * 0.95) - 1] if lat else None,
        'by_category': {k: f'{v[1]}/{v[0]}' for k, v in sorted(cats.items())},
        'misses': [r for r in done if not (r['exact_found'] or r.get('exact_found_scoped'))][:15]
                  + [r for r in pre if not r['prefix_found']][:15],
    }
    rep['samba_rows'] = rows
    print('samba', json.dumps({k: v for k, v in rep['samba'].items() if k != 'misses'}), flush=True)

    # Layer 2: freshness
    if a.write:
        probe_dir = os.path.join(root, '.finder-search-probe')
        os.makedirs(probe_dir, exist_ok=True)
        tag = f'fsprobe{int(time.time())}{rnd.randint(1000, 9999)}'
        f1, f2 = os.path.join(probe_dir, tag + '.txt'), os.path.join(probe_dir, tag + 'renamed.txt')
        rel1, rel2 = os.path.relpath(f1, root), os.path.relpath(f2, root)

        def wait(pred, limit=180):
            t0 = time.monotonic()
            while time.monotonic() - t0 < limit:
                if pred(): return round(time.monotonic() - t0, 1)
                time.sleep(1)
            return None

        def found(rel, name):
            return rel in mdsearch(share, f'kMDItemFSName=="{name}"')[0]
        open(f1, 'w').write('finder-search probe\n')
        fr = {'create_s': wait(lambda: found(rel1, tag + '.txt'))}
        os.rename(f1, f2)
        fr['rename_s'] = wait(lambda: found(rel2, tag + 'renamed.txt') and not found(rel1, tag + '.txt'))
        os.remove(f2)
        fr['delete_s'] = wait(lambda: not found(rel2, tag + 'renamed.txt'))
        os.rmdir(probe_dir)
        rep['freshness'] = fr
        print('freshness', json.dumps(fr), flush=True)

    # Verdict
    v = {'coverage': cov is None or cov >= BARS['coverage_pct'],
         'exact_recall': rep['samba']['exact_recall_pct'] >= BARS['exact_recall_pct'],
         'prefix_recall': rep['samba']['prefix_recall_pct'] >= BARS['prefix_recall_pct'],
         'latency_p95': (rep['samba']['p95_ms'] or 1e9) <= BARS['p95_ms']}
    if 'freshness' in rep:
        v['freshness'] = all(x is not None and x <= BARS['fresh_seconds'] for x in rep['freshness'].values())
    rep['verdict'] = v
    rep['pass'] = all(v.values())
    os.makedirs(a.report_dir, exist_ok=True)
    stamp = datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    base = os.path.join(a.report_dir, f'{share}-{stamp}')
    json.dump(rep, open(base + '.json', 'w'), indent=1, default=str)
    with open(base + '.md', 'w') as m:
        m.write(f"# finder-search check: {share} {stamp}\n\n**{'PASS' if rep['pass'] else 'FAIL'}** {v}\n\n")
        for k in ('coverage', 'samba', 'freshness'):
            if rep.get(k) is not None:
                m.write(f'## {k}\n\n```json\n{json.dumps(rep[k], indent=1, default=str)[:6000]}\n```\n\n')
    print('verdict', 'PASS' if rep['pass'] else 'FAIL', json.dumps(v), base + '.json', flush=True)
    return 0 if rep['pass'] else 1


if __name__ == '__main__':
    sys.exit(main())
