#!/usr/bin/env python3
"""Tests setup, sync and the settings against a fake TrueNAS: nothing real is called."""
import argparse, contextlib, importlib.machinery, importlib.util, io, json, os, sys, tempfile

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../finder-search')
loader = importlib.machinery.SourceFileLoader('fs', path)
fs = importlib.util.module_from_spec(importlib.util.spec_from_loader('fs', loader))
loader.exec_module(fs)
tmp = tempfile.mkdtemp()
fs.POINTER = f'{tmp}/pointer'
apps = {}
shares = [{'name': n, 'path': p, 'purpose': u, 'enabled': True} for n, p, u in (
    ('docs', '/mnt/ssd/docs', 'DEFAULT_SHARE'), ('films', '/mnt/hdd/films', 'MULTIPROTOCOL_SHARE'), ('backup', '/mnt/hdd/tm', 'TIMEMACHINE_SHARE'))]


def midclt(method, *args, job=False):
    if method == 'app.query':
        name = json.loads(args[0])[0][2]
        return [apps[name]] if name in apps else []
    return {'sharing.smb.query': shares, 'docker.config': {'pool': 'ssd'},
            'disk.query': [{'name': 'a', 'type': 'SSD'}, {'name': 'b', 'type': 'HDD'}],
            'pool.query': [{'name': n, 'topology': {'data': [{'disk': d, 'children': []}]}} for n, d in (('ssd', 'a'), ('hdd', 'b'))],
            'pool.dataset.query': [{'mountpoint': m, 'encrypted': m == '/mnt/hdd/films'} for m in ('/mnt/ssd', '/mnt/ssd/docs', '/mnt/hdd/films')]}[method]


fs.midclt = midclt
fs.cutover = lambda s: argparse.Namespace(check_version=lambda: None)
fs.subprocess = argparse.Namespace(run=lambda *a, **k: argparse.Namespace(stdout='HAVE_SPOTLIGHT_BACKEND_ES', returncode=0))


def setup(**given):
    a = argparse.Namespace(**{**dict(home=None, shares=None, yes=True, dry_run=True, quiet_hours_utc=None, memory=None, build=False,
                                     contents=None, encrypted_index=None, notify=None, image=None, app=None, port=None), **given})
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fs.setup(a)
    text = out.getvalue()
    return json.loads(text[text.index('{\n'):])


def check(name, ok):
    print('PASS' if ok else 'FAIL', name)
    if not ok:
        sys.exit(1)


new = setup(home='/mnt/ssd/fs', shares='docs,films', quiet_hours_utc='2-7', contents='docs')
check('SSD and hard disk shares get their own indexer', {'indexer-fast', 'indexer-heavy'} < set(new['compose']['services']))
check('Time Machine shares are left out', 'backup' not in setup(home='/mnt/ssd/fs')['settings']['shares'])
home = f'{tmp}/home'
os.makedirs(home)
s = {**new['settings'], 'home': home, 'enabled': True, 'index_dir': '/mnt/ssd/idx', 'index_names': {'fast': 'old-name'}, 'memory': '3g'}
json.dump(s, open(f'{home}/settings.json', 'w'))
open(fs.POINTER, 'w').write(home + '\n')
apps['finder-search'] = {'state': 'RUNNING'}
try:                                            # the temporary folder is not below /mnt, so only the settings step is run
    setup()
    again = None
except SystemExit as e:
    again = str(e)
check('setup without --home uses the existing installation', again and 'must be a folder inside a pool' in again)
original = fs.existing_home
fs.existing_home = lambda a: '/mnt/ssd/fs'
exists, load, opened = os.path.exists, json.load, open
fs.os.path.exists = lambda p: True if p == '/mnt/ssd/fs/settings.json' else exists(p)
fs.open = lambda p, *a: opened(f'{home}/settings.json' if p == '/mnt/ssd/fs/settings.json' else p, *a)
kept = setup()['settings']
check('it keeps every earlier choice', all(kept[k] == s[k] for k in ('enabled', 'index_dir', 'index_names', 'memory', 'quiet_hours_utc', 'shares')))
check('options change only what they name', setup(shares='films', contents='')['settings']['shares'] == {'films': {'path': '/mnt/hdd/films', 'speed': 'heavy'}})
check('--notify is kept, and "" removes it', setup(notify='https://x.test/a')['settings']['notify'] == 'https://x.test/a' and setup(notify='')['settings']['notify'] is None)
fs.os.path.exists, fs.existing_home = exists, original
os.remove(fs.POINTER)
try:
    setup(home='/mnt/ssd/other')
    refused = False
except SystemExit as e:
    refused = 'installed already' in str(e)
check('a second installation over a running app is refused', refused)

# A share that moved is followed; a deleted one is left for the user to decide
s = {'shares': {'docs': {'path': '/mnt/old/docs', 'speed': 'heavy', 'contents': True}, 'gone': {'path': '/mnt/ssd/gone', 'speed': 'fast'}}}
found = fs.smb_shares()
moved = fs.follow_moves(s, found, [n for n in s['shares'] if n in found])
check('a moved share is followed and keeps its options', moved == ['share docs: /mnt/old/docs -> /mnt/ssd/docs']
      and s['shares']['docs'] == {'path': '/mnt/ssd/docs', 'speed': 'fast', 'contents': True} and 'gone' in s['shares'])

sent = []
fs.urllib.request.urlopen = lambda r, timeout: sent.append((r.get_header('Content-type'), r.data)) or io.BytesIO()
for url in ('https://hooks.slack.com/x', 'https://discord.com/api/webhooks/x', 'https://ntfy.sh/x'):
    fs.notify({'notify': url}, 'é')
check('notifications fit Slack, Discord and ntfy', [json.loads(d) if 'json' in k else d.decode() for k, d in sent] == [{'text': 'é'}, {'content': 'é'}, 'é'])
