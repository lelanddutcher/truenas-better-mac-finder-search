#!/usr/bin/env python3
"""Tests the SMB switch-over against a fake TrueNAS: nothing real is called."""
import copy, importlib.util, json, os, sys, tempfile

os.environ.update(FS_HOME=(home := tempfile.mkdtemp()), FS_STATE_DIR=home, SHARES='')
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../cutover/cutover.py')
spec = importlib.util.spec_from_file_location('cutover', path)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

LEGACY = {'auxsmbconf': 'veto files = /x/\nspotlight = no', 'recyclebin': True, 'guestok': False}
nas = {'version': '25.10.7', 'smb_options': 'server multi channel support = yes', 'restarts': 0, 'shares': [
    {'id': 1, 'name': 'plain', 'purpose': 'DEFAULT_SHARE', 'options': {'aapl_name_mangling': True, 'hostsallow': ['10.0.0.0/8'], 'hostsdeny': []}},
    {'id': 2, 'name': 'multi', 'purpose': 'MULTIPROTOCOL_SHARE', 'options': {'aapl_name_mangling': False}},
    {'id': 3, 'name': 'old', 'purpose': 'LEGACY_SHARE', 'options': dict(LEGACY)},
    {'id': 4, 'name': 'backup', 'purpose': 'TIMEMACHINE_SHARE', 'options': {}}]}
before = copy.deepcopy(nas)


def midclt(method, *args, job=False):
    if method == 'system.info': return {'version': nas['version']}
    if method == 'smb.config': return {'smb_options': nas['smb_options'], **nas.get('extra', {})}
    if method == 'sharing.smb.query': return copy.deepcopy(nas['shares'])
    if method == 'smb.update':
        nas['smb_options'] = json.loads(args[0])['smb_options']; nas['restarts'] += 1; return {}
    if method == 'sharing.smb.update':
        next(s for s in nas['shares'] if s['id'] == int(args[0])).update(json.loads(args[1])); return {}
    raise AssertionError(method)


c.midclt, c.verify = midclt, lambda: 0
share = lambda n: next(s for s in nas['shares'] if s['name'] == n)


def refuses(f):
    state = copy.deepcopy(nas)
    try:
        f()
    except SystemExit:
        return state == nas
    return False


def check(name, ok):
    print('PASS' if ok else 'FAIL', name)
    if not ok: sys.exit(1)


c.SHARES = ['plain', 'backup']
check('an unsupported purpose changes nothing at all', refuses(c.apply))
c.SHARES = ['nope']
check('an unknown share is refused', refuses(c.apply))
nas['version'] = '28.0.0'; c.SHARES = ['plain']
check('an untested TrueNAS version is refused', refuses(c.apply))
nas['version'] = '27.0.1'; nas['extra'] = {'search_protocols': ['SPOTLIGHT']}
check("it is refused while TrueNAS's own search is on", refuses(c.apply))
del nas['extra']
nas['version'] = '25.10.7'
c.plan()
check('plan writes nothing', nas == before)
c.apply()
check('plain share: search on, own options kept', share('plain')['purpose'] == 'LEGACY_SHARE' and c.is_set(share('plain'))
      and share('plain')['options']['hostsallow'] == ['10.0.0.0/8'] and share('plain')['options']['aapl_name_mangling'] is True)
check('other shares untouched', share('multi') == before['shares'][1] and share('old') == before['shares'][2])
check('existing SMB options kept', nas['smb_options'].startswith('server multi channel support = yes\n# finder-search begin'))
c.SHARES = ['plain', 'multi', 'old']
c.apply()
check('adding shares later does not restart SMB again', nas['restarts'] == 1)
check('multiprotocol keeps its oplock settings', share('multi')['options']['auxsmbconf'].startswith('oplocks = no'))
check('legacy share keeps its own lines, "spotlight = no" is replaced', share('old')['options'] == {**LEGACY, 'auxsmbconf': 'veto files = /x/\nspotlight = yes'})
c.apply()
check('running it again changes nothing', nas['restarts'] == 1)
nas['smb_options'] += '\nlog level = 1'      # the user changes something of their own afterwards
c.rollback()
check('rollback restores every share', nas['shares'] == before['shares'])
check('rollback removes only our lines', nas['smb_options'] == 'server multi channel support = yes\nlog level = 1')
check('a second rollback is refused', refuses(c.rollback))
