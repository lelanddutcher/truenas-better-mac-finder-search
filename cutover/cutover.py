#!/usr/bin/env python3
"""finder-search cut-over for TrueNAS's own Samba (run on the NAS as root).

  plan      print what would change (no writes)
  apply     back up, set the chosen shares to purpose LEGACY_SHARE with 'spotlight = yes' (SMB reload only),
            then set the global Spotlight settings (ONE SMB restart: every Mac mount blips and reconnects)
  verify    check the running config; exit 1 if anything is missing (run after every TrueNAS update)
  rollback  restore the global settings and every share from the backup taken by 'apply'

Why LEGACY_SHARE: in TrueNAS 25.10 it is the only purpose with a per-share extra-settings field. For the
DEFAULT/MULTIPROTOCOL purposes the generated share config is identical apart from 'spotlight = yes' and two
explicit Samba defaults (guest ok = no, nt acl support = yes); MULTIPROTOCOL's oplock settings are carried in the
extra settings. Shares not listed keep 'spotlight = no' (Samba's default).

Config: SHARES (space-separated share names), FS_MAX_RESULTS, FS_ES_INDEX, FS_STATE_DIR.
"""
import copy, json, os, subprocess, sys, time

SHARES = os.environ.get('SHARES', '').split()
STATE = os.environ.get('FS_STATE_DIR', os.path.join(os.environ.get('FS_HOME', '/mnt/POOL/Apps/finder-search'), 'cutover'))
INDEX = os.environ.get('FS_ES_INDEX', 'files-*')
MAX_RESULTS = os.environ.get('FS_MAX_RESULTS', '250')
# extended Finder kind table (tools/make_kind_mappings.py)
MAPPINGS = os.environ.get('FS_MAPPINGS', os.path.join(os.environ.get('FS_HOME', '/mnt/POOL/Apps/finder-search'), 'config/elasticsearch_mappings.json'))
GLOBAL_LINES = [
    '# finder-search begin',
    'rpc_server:mdssvc = embedded',
    'spotlight backend = elasticsearch',
    'elasticsearch:address = 127.0.0.1',
    'elasticsearch:port = 9200',
    f'elasticsearch:index = {INDEX}',
    f'elasticsearch:max results = {MAX_RESULTS}',
    'elasticsearch:ignore unknown attribute = yes',
    'elasticsearch:ignore unknown type = yes',
    'elasticsearch:default_fields = "file.filename", "file.filename.fulltext", "file.filename.chunks"',
    f'elasticsearch:mappings = {MAPPINGS}',
    '# finder-search end',
]
BACKUP = os.path.join(STATE, 'backup.json')


def midclt(*args, job=False):
    cmd = ['midclt', 'call'] + (['--job'] if job else []) + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f'midclt {args[0]} failed: {p.stderr.strip()[-500:]}')
    out = p.stdout.strip().splitlines()
    return json.loads(out[-1]) if out else None


def strip_ours(text):
    out, skip = [], False
    for line in (text or '').splitlines():
        if line.strip() == '# finder-search begin':
            skip = True
            continue
        if line.strip() == '# finder-search end':
            skip = False
            continue
        if not skip:
            out.append(line)
    return '\n'.join(out).strip()


def legacy_options(share):
    o = share['options']
    aux = ['spotlight = yes']
    if share['purpose'] == 'MULTIPROTOCOL_SHARE':
        aux = ['oplocks = no', 'level2 oplocks = no'] + aux
    elif share['purpose'] != 'DEFAULT_SHARE':
        raise SystemExit(f"{share['name']}: purpose {share['purpose']} is not supported (only DEFAULT/MULTIPROTOCOL)")
    return {'recyclebin': False, 'path_suffix': None, 'hostsallow': o.get('hostsallow', []),
            'hostsdeny': o.get('hostsdeny', []), 'home': False, 'timemachine': False, 'timemachine_quota': 0,
            'guestok': False, 'streams': True, 'durablehandle': True, 'shadowcopy': True, 'fsrvp': False,
            'acl': True, 'afp': False, 'auxsmbconf': '\n'.join(aux),
            'aapl_name_mangling': o.get('aapl_name_mangling', False)}


def shares_by_name():
    return {s['name']: s for s in midclt('sharing.smb.query')}


def testparm_share(name):
    p = subprocess.run(['testparm', '-s', '--section-name', name, '--parameter-name', 'spotlight'],
                       capture_output=True, text=True)
    return p.stdout.strip()


def testparm_global(param):
    p = subprocess.run(['testparm', '-s', '--parameter-name', param], capture_output=True, text=True)
    return p.stdout.strip()


def plan():
    cfg = midclt('smb.config')
    byname = shares_by_name()
    print('global smb_options after apply:\n  ' + (strip_ours(cfg['smb_options']) + '\n' + '\n'.join(GLOBAL_LINES)).strip().replace('\n', '\n  '))
    for n in SHARES:
        s = byname[n]
        if s['purpose'] == 'LEGACY_SHARE' and 'spotlight = yes' in s['options'].get('auxsmbconf', ''):
            print(f'share {n}: already set')
            continue
        print(f"share {n}: {s['purpose']} -> LEGACY_SHARE, extra settings: {legacy_options(s)['auxsmbconf']!r}")
    others = sorted(set(byname) - set(SHARES))
    print('unchanged (search stays off):', ', '.join(others))


def apply():
    if not SHARES:
        raise SystemExit('SHARES is empty')
    os.makedirs(STATE, exist_ok=True)
    cfg = midclt('smb.config')
    byname = shares_by_name()
    missing = [n for n in SHARES if n not in byname]
    if missing:
        raise SystemExit(f'unknown shares: {missing}')
    backup = {'taken': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'smb_options': cfg['smb_options'],
              'shares': {n: {'id': byname[n]['id'], 'purpose': byname[n]['purpose'], 'options': byname[n]['options']}
                         for n in SHARES}}
    if not os.path.exists(BACKUP):          # keep the first, pre-cut-over backup
        json.dump(backup, open(BACKUP, 'w'), indent=1)
    json.dump(backup, open(os.path.join(STATE, f"backup-{backup['taken']}.json"), 'w'), indent=1)
    for n in SHARES:                         # SMB reload only; Spotlight service still off globally
        s = byname[n]
        if s['purpose'] == 'LEGACY_SHARE' and 'spotlight = yes' in s['options'].get('auxsmbconf', ''):
            print(f'share {n}: already set')
            continue
        midclt('sharing.smb.update', str(s['id']), json.dumps({'purpose': 'LEGACY_SHARE', 'options': legacy_options(s)}))
        print(f'share {n}: set')
    t = time.time()
    new = (strip_ours(cfg['smb_options']) + '\n' + '\n'.join(GLOBAL_LINES)).strip()
    print('global: applying (SMB restart) at', time.strftime('%H:%M:%SZ', time.gmtime()), flush=True)
    midclt('smb.update', json.dumps({'smb_options': new}))
    print(f'global: applied in {time.time() - t:.1f}s at', time.strftime('%H:%M:%SZ', time.gmtime()))
    return verify()


def verify():
    ok = True
    for param, want in (('rpc_server:mdssvc', 'embedded'), ('spotlight backend', 'elasticsearch')):
        got = testparm_global(param)
        good = got.lower() == want
        ok &= good
        print(f"global {param} = {got!r} {'OK' if good else 'MISSING'}")
    for n in SHARES:
        got = testparm_share(n)
        good = got.lower() == 'yes'
        ok &= good
        print(f"share {n} spotlight = {got!r} {'OK' if good else 'MISSING'}")
    active = subprocess.run(['systemctl', 'is-active', 'smbd'], capture_output=True, text=True).stdout.strip()
    print('smbd', active)
    ok &= active == 'active'
    print('verify', 'OK' if ok else 'FAILED')
    return 0 if ok else 1


def rollback():
    b = json.load(open(BACKUP))
    for n, s in b['shares'].items():
        midclt('sharing.smb.update', str(s['id']), json.dumps({'purpose': s['purpose'], 'options': s['options']}))
        print(f'share {n}: restored to {s["purpose"]}')
    print('global: restoring (SMB restart) at', time.strftime('%H:%M:%SZ', time.gmtime()), flush=True)
    midclt('smb.update', json.dumps({'smb_options': b['smb_options']}))
    print('rolled back at', time.strftime('%H:%M:%SZ', time.gmtime()))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'help'
    sys.exit({'plan': plan, 'apply': apply, 'verify': verify, 'rollback': rollback}.get(cmd, lambda: print(__doc__) or 2)() or 0)
