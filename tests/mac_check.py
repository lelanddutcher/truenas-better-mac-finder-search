#!/usr/bin/env python3
"""finder-search Mac check (layer 4 + 5): the Mac's own Spotlight finds the same files through the share.

Input: a JSON report from fsearch_check.py (its sampled files) and a mounted share.
For each sampled file it runs mdfind -onlyin <mount> with
  exact:  kMDItemFSName == "<name>"
  finder: kMDItemDisplayName == "<token>*"cdw     (what typing a word in the Finder search bar sends)
and records found / not found and time. It also measures the brute-force rate (a directory walk over SMB
for --walk-seconds) to estimate how long Finder takes without the index.
"""
import argparse, json, os, statistics, subprocess, sys, time


def mdfind(mount, query):
    t = time.monotonic()
    p = subprocess.run(['mdfind', '-onlyin', mount, query], capture_output=True, timeout=120)
    ms = (time.monotonic() - t) * 1000
    real = os.path.realpath(mount)
    out = []
    for l in p.stdout.decode('utf-8', 'replace').splitlines():
        l = l.replace('/System/Volumes/Data', '', 1) if l.startswith('/System/Volumes/Data') else l
        if l.startswith(real + '/'):
            out.append(l[len(real) + 1:])
    return out, ms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', required=True)
    ap.add_argument('--mount', required=True)
    ap.add_argument('--walk-seconds', type=int, default=60)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    mount = os.path.realpath(a.mount)
    st = subprocess.run(['mdutil', '-s', mount], capture_output=True, text=True).stdout
    rep = {'mount': mount, 'mdutil': st.strip().splitlines()[-1].strip() if st.strip() else ''}
    src = json.load(open(a.report))
    rows = []
    for r in src.get('samba_rows', []):
        if 'skipped' in r:
            continue
        rel, name = r['rel'], os.path.basename(r['rel'])
        res, ms = mdfind(mount, f'kMDItemFSName == "{name}"')
        row = {'rel': rel, 'exact_found': rel in res, 'exact_ms': round(ms), 'exact_n': len(res),
               'samba_exact_found': r.get('exact_found')}
        if r.get('prefix_term'):
            res2, ms2 = mdfind(mount, f'kMDItemDisplayName == "{r["prefix_term"]}*"cdw')
            row.update(finder_found=rel in res2, finder_ms=round(ms2), finder_n=len(res2),
                       finder_truncated=len(res2) >= 100 and rel not in res2)
        rows.append(row)
    lat = sorted([x['exact_ms'] for x in rows] + [x['finder_ms'] for x in rows if 'finder_ms' in x])
    fin = [x for x in rows if 'finder_found' in x and not x['finder_truncated']]
    rep['mac'] = {
        'queries': len(rows),
        'exact_recall_pct': round(100.0 * sum(x['exact_found'] for x in rows) / max(1, len(rows)), 2),
        'exact_vs_samba_disagree': sum(1 for x in rows if x['exact_found'] != x['samba_exact_found']),
        'finder_recall_pct': round(100.0 * sum(x['finder_found'] for x in fin) / max(1, len(fin)), 2),
        'finder_truncated': sum(1 for x in rows if x.get('finder_truncated')),
        'p50_ms': round(statistics.median(lat)) if lat else None,
        'p95_ms': lat[int(len(lat) * 0.95) - 1] if lat else None,
        'misses': [x for x in rows if not x['exact_found']][:15],
    }
    print('mac', json.dumps({k: v for k, v in rep['mac'].items() if k != 'misses'}), flush=True)

    # Brute force baseline: how many entries per second a plain walk over SMB reaches.
    n, t0 = 0, time.monotonic()
    for _, dirs, files in os.walk(mount):
        n += len(dirs) + len(files)
        if time.monotonic() - t0 > a.walk_seconds:
            break
    secs = time.monotonic() - t0
    total = src['coverage']['on_disk']
    rep['brute_force'] = {'entries': n, 'seconds': round(secs, 1), 'per_second': round(n / secs),
                          'estimated_full_walk_minutes': round(total / max(1, n / secs) / 60, 1)}
    print('brute_force', json.dumps(rep['brute_force']), flush=True)
    json.dump(rep, open(a.out, 'w'), indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
