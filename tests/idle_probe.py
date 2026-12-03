#!/usr/bin/env python3
"""Layer 6: does search keep working on a mount that sits idle? Query every --every seconds for --minutes."""
import argparse, json, subprocess, sys, time
ap = argparse.ArgumentParser(); ap.add_argument('--mount', required=True)
ap.add_argument('--every', type=int, default=120); ap.add_argument('--minutes', type=int, default=40)
ap.add_argument('--rare', required=True, help='a file name that exists once'); ap.add_argument('--common', default='README.md')
a = ap.parse_args(); end = time.time() + a.minutes * 60; rows = []
while time.time() < end:
    for q in (a.rare, a.common):
        t = time.time()
        n = len(subprocess.run(['mdfind', '-onlyin', a.mount, f'kMDItemFSName == "{q}"'], capture_output=True, text=True).stdout.splitlines())
        rows.append({'t': time.strftime('%H:%M:%SZ', time.gmtime()), 'q': q, 'n': n, 's': round(time.time() - t, 2)})
        print(json.dumps(rows[-1]), flush=True)
    time.sleep(a.every)
bad = [r for r in rows if r['n'] == 0]
print('SUMMARY', json.dumps({'queries': len(rows), 'zero_results': len(bad), 'first_zero': bad[0]['t'] if bad else None}))
