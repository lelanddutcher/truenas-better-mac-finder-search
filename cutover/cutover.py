#!/usr/bin/env python3
"""finder-search cut-over for TrueNAS's own Samba (run on the NAS as root).

  plan      print what would change (no writes)
  apply     back up, set the chosen shares to purpose LEGACY_SHARE with 'spotlight = yes' (SMB reload only),
            then set the global Spotlight settings (ONE SMB restart: every Mac mount blips and reconnects)
  verify    check the running config; exit 1 if anything is missing (run after every TrueNAS update)
  rollback  restore every share from the backup taken by 'apply' and remove our global lines

Why LEGACY_SHARE: in TrueNAS 25.10 it is the only purpose with a per-share extra-settings field. For the
DEFAULT/MULTIPROTOCOL purposes the generated share config is identical apart from 'spotlight = yes' and two
explicit Samba defaults (guest ok = no, nt acl support = yes); MULTIPROTOCOL's oplock settings are carried in the
extra settings. Shares not listed keep 'spotlight = no' (Samba's default).

Normally run through ./finder-search (enable, disable, doctor).
Config: SHARES (space-separated share names), FS_HOME, FS_MAX_RESULTS, FS_ES_INDEX, FS_STATE_DIR.
"""
import json, os, subprocess, sys, time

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
    if share['purpose'] == 'LEGACY_SHARE':       # keep everything, only add our line
        lines = [l for l in (o.get('auxsmbconf') or '').splitlines() if l.split('=')[0].strip().lower() != 'spotlight']
        return {**o, 'auxsmbconf': '\n'.join(lines + aux).strip()}
    if share['purpose'] == 'MULTIPROTOCOL_SHARE':
        aux = ['oplocks = no', 'level2 oplocks = no'] + aux
    elif share['purpose'] != 'DEFAULT_SHARE':
        raise SystemExit(f"{share['name']}: purpose {share['purpose']} is not supported (only DEFAULT, MULTIPROTOCOL and LEGACY)")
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


def is_set(share):
    lines = [l.replace(' ', '').lower() for l in (share['options'].get('auxsmbconf') or '').splitlines()]
    return share['purpose'] == 'LEGACY_SHARE' and 'spotlight=yes' in lines


def wanted_global(current):
    return (strip_ours(current) + '\n' + '\n'.join(GLOBAL_LINES)).strip()


def check_version():
    version = midclt('system.info')['version']
    if not version.startswith(('25.10', '27.0')) and os.environ.get('FS_ALLOW_UNTESTED') != '1':
        raise SystemExit(f'TrueNAS {version}: only 25.10 and 27.0 are tested. Set FS_ALLOW_UNTESTED=1 to try anyway.')


def selected(byname):
    if not SHARES:
        raise SystemExit('SHARES is empty')
    missing = [n for n in SHARES if n not in byname]
    if missing:
        raise SystemExit(f'unknown shares: {missing}')
    return [byname[n] for n in SHARES]


def plan():
    cfg = midclt('smb.config')
    byname = shares_by_name()
    shares = selected(byname)
    new = wanted_global(cfg['smb_options'])
    if new == (cfg['smb_options'] or '').strip():
        print('global SMB settings: already set (no SMB restart)')
    else:
        print('global SMB settings after this (one SMB restart):\n  ' + new.replace('\n', '\n  '))
    for s in shares:
        if is_set(s):
            print(f"share {s['name']}: already set")
        else:
            print(f"share {s['name']}: {s['purpose']} -> LEGACY_SHARE, extra settings: {legacy_options(s)['auxsmbconf']!r}")
    print('unchanged shares:', ', '.join(sorted(set(byname) - set(SHARES))) or 'none')


def apply():
    check_version()
    os.makedirs(STATE, exist_ok=True)
    cfg = midclt('smb.config')
    if 'SPOTLIGHT' in cfg.get('search_protocols', []):
        raise SystemExit("TrueNAS's own search (TrueSearch) is on. Switch it off first: System > Services > SMB > "
                         'Advanced Settings > Enable Search (Spotlight).')
    shares = selected(shares_by_name())
    changes = {s['name']: legacy_options(s) for s in shares if not is_set(s)}      # also validates every purpose first
    # The backup keeps each share as it was before its FIRST change; later runs only add shares
    backup = json.load(open(BACKUP)) if os.path.exists(BACKUP) else {
        'taken': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'smb_options': cfg['smb_options'], 'shares': {}}
    for s in shares:
        if s['name'] in changes:
            backup['shares'].setdefault(s['name'], {'id': s['id'], 'purpose': s['purpose'], 'options': s['options']})
    with open(BACKUP + '.new', 'w') as f:
        json.dump(backup, f, indent=1)
    os.replace(BACKUP + '.new', BACKUP)
    for s in shares:                         # SMB reload only
        if s['name'] not in changes:
            print(f"share {s['name']}: already set")
            continue
        midclt('sharing.smb.update', str(s['id']), json.dumps({'purpose': 'LEGACY_SHARE', 'options': changes[s['name']]}))
        print(f"share {s['name']}: set")
    new = wanted_global(cfg['smb_options'])
    if new == (cfg['smb_options'] or '').strip():
        print('global: already set, no SMB restart')
    else:
        t = time.time()
        midclt('smb.update', json.dumps({'smb_options': new}))
        print(f'global: applied, SMB restarted in {time.time() - t:.1f}s')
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
    if not os.path.exists(BACKUP):
        raise SystemExit(f'no backup at {BACKUP}')
    b = json.load(open(BACKUP))
    current = {s['id']: s for s in midclt('sharing.smb.query')}
    for n, s in b['shares'].items():
        if s['id'] not in current:
            print(f'share {n}: deleted since, skipped')
            continue
        midclt('sharing.smb.update', str(s['id']), json.dumps({'purpose': s['purpose'], 'options': s['options']}))
        print(f"share {n}: restored to {s['purpose']}")
    # Remove only our own lines, so SMB options that were changed since the backup stay
    options = midclt('smb.config')['smb_options'] or ''
    if strip_ours(options) != options.strip():
        midclt('smb.update', json.dumps({'smb_options': strip_ours(options)}))
        print('global: search settings removed (SMB restarted)')
    os.replace(BACKUP, BACKUP + time.strftime('.restored-%Y%m%dT%H%M%SZ', time.gmtime()))
    return 0


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'help'
    sys.exit({'plan': plan, 'apply': apply, 'verify': verify, 'rollback': rollback}.get(cmd, lambda: print(__doc__) or 2)() or 0)
