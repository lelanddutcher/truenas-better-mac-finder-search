#!/usr/bin/env python3
"""Integration test for the indexer: real files, real fanotify events, a real Elasticsearch.

Needs Linux, root, Docker, and a scratch directory on a real filesystem (ext4, xfs, ZFS; not overlayfs).
It starts its own Elasticsearch and indexer, and touches nothing else.

  python3 tests/live_updates_test.py --image local/finder-search-indexer:es9 --scratch /some/empty/dir
"""
import argparse, json, os, plistlib, shutil, struct, subprocess, sys, threading, time, urllib.request, zipfile

ap = argparse.ArgumentParser()
ap.add_argument('--image', required=True)
ap.add_argument('--scratch', required=True, help='an empty or missing directory; removed at the end')
ap.add_argument('--port', type=int, default=19200)
ap.add_argument('--samba-image', help='also ask a real Samba the questions Finder asks (image built from samba/)')
a = ap.parse_args()
HERE = os.path.dirname(os.path.abspath(__file__))
S = os.path.abspath(a.scratch)
if os.path.exists(S) and os.listdir(S):
    sys.exit(f'{S} is not empty')
A, B, C, OUT = S + '/share-a', S + '/share-b', S + '/share-c', S + '/outside'   # A, B, OUT: one filesystem
NET, ES_C, IX_C, SMB_C, GW_C = (f'fs-test-{x}-{a.port}' for x in ('net', 'es', 'indexer', 'samba', 'gateway'))
URL = f'http://127.0.0.1:{a.port}'
failed = []


def sh(*c, check=True):
    p = subprocess.run(c, capture_output=True, text=True)
    if check and p.returncode:
        raise SystemExit(f'{" ".join(c)}: {p.stderr[-800:]}')
    return p.stdout + p.stderr


def es(path, body=None):
    r = urllib.request.Request(URL + path, json.dumps(body).encode() if body else None, {'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(r, timeout=20))


def docs():
    es('/files-test/_refresh')
    r = es('/files-test/_search', {'size': 10000, '_source': True, 'query': {'match_all': {}}})
    return {h['_source']['path']['real']: h['_source']['file'] for h in r['hits']['hits']}


def disk():
    return {os.path.join(d, n) for root in (A, B, C) for d, ds, fs in os.walk(root) for n in ds + fs}


def write(path, data=b'x'):
    with open(path, 'wb') as f:
        f.write(data)


def pdf(words):
    """The smallest PDF that holds these words"""
    stream = f'BT /F1 12 Tf 72 720 Td ({words}) Tj ET'.encode()
    parts = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
             b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>',
             b'<</Length %d>>stream\n%s\nendstream' % (len(stream), stream), b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>']
    out, offsets = b'%PDF-1.4\n', []
    for n, part in enumerate(parts, 1):
        offsets.append(len(out))
        out += b'%d 0 obj%s endobj\n' % (n, part)
    table = b''.join(b'%010d 00000 n \n' % o for o in offsets)
    return out + b'xref\n0 6\n0000000000 65535 f \n' + table + b'trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF' % len(out)


def until(name, ok, seconds=12):
    end, last = time.time() + seconds, None
    while time.time() < end:
        try:
            last = ok()
            if last is True:
                print('PASS', name, flush=True)
                return
        except Exception as e:
            last = repr(e)
        time.sleep(0.5)
    failed.append(name)
    print('FAIL', name, '->', last, flush=True)


def same():
    d, i = disk(), set(docs())
    return True if d == i else f'missing {len(d - i)} {sorted(d - i)[:3]}, stale {len(i - d)} {sorted(i - d)[:3]}'


def start_indexer(*args):
    sh('docker', 'rm', '-f', IX_C, check=False)
    sh('docker', 'run', '-d', '--name', IX_C, '--network', NET, '--privileged',
       '-v', f'{S}/config.yml:/etc/fs2es-indexer/config.yml:ro',
       '-v', f'{HERE}/../config/es-index-settings.json:/etc/fs2es-indexer/es-index-settings.json:ro',
       '-v', f'{HERE}/../config/es-index-mapping.json:/etc/fs2es-indexer/es-index-mapping.json:ro',
       '-v', f'{S}:{S}:ro,rslave', a.image, *args)


def finder(query):
    """The file names Samba's Spotlight service answers with, as an administrator of the test server"""
    p = subprocess.run(['docker', 'exec', SMB_C, 'mdsearch', '-U', 'fsadmin%test-only', 'localhost', 'share-a', query],
                       capture_output=True, text=True)
    return sorted(line.rsplit('/', 1)[-1] for line in p.stdout.splitlines() if line.strip()) or p.stderr[-200:]


def logs():
    return sh('docker', 'logs', IX_C, check=False)


try:
    for d in (A, B, C, OUT):
        os.makedirs(d)
    os.makedirs(A + '/Shoot/day1')
    for n in range(350):
        write(f'{A}/Shoot/day1/HYPERLAPSE_{n:04}.DNG', b'raw')
    write(A + '/Shootout.txt'); write(B + '/keep.txt'); write(B + '/changed-offline.txt', b'1')
    cfg = {'directories': [A, B, C], 'content_directories': [A], 'wait_time': '3650d', 'use_fanotify': True, 'exclusions': {'partial_paths': ['/.DS_Store']},
           'elasticsearch': {'url': f'http://{ES_C}:9200', 'index': 'files-test', 'bulk_size': 100, 'index_file_dates': True}}
    json.dump(cfg, open(S + '/config.yml', 'w'))
    sh('docker', 'network', 'create', NET, check=False)
    sh('docker', 'run', '-d', '--name', ES_C, '--network', NET, '-p', f'127.0.0.1:{a.port}:9200', '-e', 'discovery.type=single-node',
       '-e', 'xpack.security.enabled=false', '-e', 'xpack.ml.enabled=false', '-e', 'ES_JAVA_OPTS=-Xms512m -Xmx512m',
       '-e', 'cluster.routing.allocation.disk.threshold_enabled=false', 'elasticsearch:9.4.10')
    until('Elasticsearch is up', lambda: es('/_cluster/health')['status'] in ('green', 'yellow'), 90)
    start_indexer('daemon')
    until('first crawl indexes everything', same, 40)
    until('daemon waits with wait_time 3650d (32-bit poll limit)', lambda: 'Monitoring changes' in logs() and 'Traceback' not in logs())

    with open(B + '/new.mov', 'wb') as f:          # like a copy from a Mac: create, write, close later
        f.flush(); time.sleep(2); f.write(b'v' * 123456)
    until('new file gets its final size', lambda: docs().get(B + '/new.mov', {}).get('filesize') == 123456)
    write(B + '/new.mov', b'v' * 10)
    until('rewritten file gets its new size', lambda: docs()[B + '/new.mov']['filesize'] == 10)

    os.rename(A + '/Shoot', A + '/Shoot 2')
    until('folder rename moves all 352 entries', same)
    until('similar name "Shootout.txt" survives', lambda: A + '/Shootout.txt' in docs())
    os.rename(A + '/Shoot 2/day1', OUT + '/day1')
    until('folder moved out of the share disappears', same)
    write(A + '/clip.mov'); os.makedirs(A + '/Edit')
    until('new file and folder', same)
    os.rename(A + '/clip.mov', A + '/Edit/clip final.mov')
    until('file moved to another folder under a new name', same)
    os.rename(OUT + '/day1', B + '/day1')
    until('folder moved into the share appears', same)
    shutil.rmtree(B + '/day1')
    until('deleted folder disappears', same)
    write(A + '/Café 🎁 "quoted".txt'); os.makedirs(A + '/x/y/z'); write(A + '/x/y/z/deep.txt')
    until('unusual names and nested new folders', same)

    # What a Mac stores next to the file: tags (added long after the file was written) and the creation date
    write(A + '/tagged.txt')
    until('file to tag', same)
    os.setxattr(A + '/tagged.txt', 'user.DosStream.com.apple.metadata\uf022_kMDItemUserTags:$DATA',
                plistlib.dumps(['Client X\n6', 'Red\n6'], fmt=plistlib.FMT_BINARY) + b'\0')
    os.setxattr(A + '/tagged.txt', 'user.DOSATTRIB',
                struct.pack('<HHIIIQ', 0, 5, 5, 0x11, 0x20, (1262304000 + 11644473600) * 10 ** 7))      # 2010-01-01
    until('tags are indexed without their colour', lambda: docs()[A + '/tagged.txt'].get('tags') == ['Client X', 'Red'])
    until("the Mac's creation date is used", lambda: docs()[A + '/tagged.txt']['created'] == 1262304000)
    write(A + '/plain date.txt')
    until('without one, the creation date is that of the filesystem', lambda: abs(docs()[A + '/plain date.txt']['created'] - time.time()) < 60)

    if a.samba_image:
        write(A + '/contract.pdf', pdf('Agreement about lighthouse photography'))
        with zipfile.ZipFile(A + '/brief.docx', 'w') as z:
            z.writestr('word/document.xml', '<w:p><w:r><w:t>Light</w:t></w:r><w:r><w:t>house scene</w:t></w:r></w:p><w:p><w:r><w:t>Second</w:t></w:r></w:p>')
        write(A + '/notes.md', 'Meet at the lighthouse'.encode()); write(B + '/other share.md', b'lighthouse')
        write(A + '/damaged.pdf', b'%PDF-1.4 lighthouse'); write(A + '/fake.docx', b'not a zip')
        write(A + '/old take.mov', b'v'); os.utime(A + '/old take.mov', (1262304000, 1262304000))
        for name, size in (('Trip Lisbon.mov', 5000), ('Trip notes.txt', 10), ('iPhone15Pro.jpg', 9000), ('MyTikTokClip.mp4', 1)):
            write(f'{A}/{name}', b'x' * size)
        os.makedirs(A + '/Trip')
        until('files for the Samba test are indexed', same)
        sh('docker', 'run', '-d', '--name', GW_C, '--network', NET, '-e', 'LISTEN_HOST=0.0.0.0', '-e', f'UPSTREAM_HOST={ES_C}',
           '-e', 'UPSTREAM_PORT=9200', '--entrypoint', 'python', a.image, '/opt/gateway.py')
        sh('docker', 'run', '-d', '--name', SMB_C, '--network', NET, '-v', f'{S}:{S}:ro',
           '-v', f'{HERE}/../config/elasticsearch_mappings.json:/etc/samba/fs-mappings.json:ro',
           '-e', f'SHARES=share-a:{A}:nfs4', '-e', 'SMB_USER=tester', '-e', 'SMB_PASS=test-only', '-e', f'ES_HOST={GW_C}',
           '-e', 'ES_INDEX=files-*', '-e', 'ES_MAX_RESULTS=250', '-e', 'ES_MAPPINGS=/etc/samba/fs-mappings.json',
           '-e', 'ES_DEFAULT_FIELDS="file.filename", "file.filename.fulltext", "file.filename.chunks"', a.samba_image)
        for name, query, want in (
                ('exact name', 'kMDItemFSName=="Trip notes.txt"', ['Trip notes.txt']),
                ('starts with', 'kMDItemFSName=="trip*"', ['Trip', 'Trip Lisbon.mov', 'Trip notes.txt']),
                ('part of a CamelCase name', 'kMDItemFSName=="clip*"', ['MyTikTokClip.mp4', 'clip final.mov']),
                ('middle of a word', 'kMDItemFSName=="iktokc*"', ['MyTikTokClip.mp4']),
                ('middle of a word, with a kind', 'kMDItemContentTypeTree=="public.movie"&&kMDItemFSName=="iktokc*"', ['MyTikTokClip.mp4']),
                ('no such name anywhere', 'kMDItemFSName=="zzqqx*"', ''),
                ('letters next to digits', 'kMDItemFSName=="pro*"', ['iPhone15Pro.jpg']),
                ('kind folder', 'kMDItemContentTypeTree=="public.folder"&&kMDItemFSName=="trip*"', ['Trip']),
                ('kind movie', 'kMDItemContentTypeTree=="public.movie"&&kMDItemFSName=="trip*"', ['Trip Lisbon.mov']),
                ('kind image', 'kMDItemContentTypeTree=="public.image"&&kMDItemFSName=="iphone*"', ['iPhone15Pro.jpg']),
                ('size', 'kMDItemFSSize>"4000"&&kMDItemFSName=="trip*"', ['Trip Lisbon.mov']),
                ('tag', 'kMDItemUserTags=="red"', ['tagged.txt']),
                ('tag with a space', 'kMDItemUserTags=="Client X"', ['tagged.txt']),
                ('changed between two dates', 'InRange(kMDItemFSContentChangeDate,$time.iso(2009-12-01T00:00:00Z),$time.iso(2010-02-01T00:00:00Z))', ['old take.mov']),
                ('created between two dates', 'InRange(kMDItemFSCreationDate,$time.iso(2009-12-01T00:00:00Z),$time.iso(2010-02-01T00:00:00Z))', ['tagged.txt']),
                ('words inside PDF, Word and text files', 'kMDItemTextContent=="lighthouse*"', ['brief.docx', 'contract.pdf', 'notes.md'])):
            until('Samba answers: ' + name, lambda: True if finder(query) == want else finder(query), 10)
        # The order must also hold for a folder that is newer than the files (another segment of the index)
        write(A + '/zeta one.txt'); until('older file for the order test', same)
        time.sleep(2); os.makedirs(A + '/zeta folder with a long name'); until('newer folder for the order test', same)
        def first():
            out = subprocess.run(['docker', 'exec', SMB_C, 'mdsearch', '-U', 'fsadmin%test-only', 'localhost', 'share-a', 'kMDItemFSName=="zeta*"'],
                                 capture_output=True, text=True).stdout.split('\n')
            return True if out[0].endswith('/zeta folder with a long name') else out
        until('Samba lists folders first, also newer ones', first, 10)
        check = lambda name, ok: until(name, lambda: ok, 0.1)
        check('contents of a share without that option stay out', all('content' not in h['_source'] for h in es(
            '/files-test/_search', {'query': {'prefix': {'path.real': B}}})['hits']['hits']))
        write_try = subprocess.run(['docker', 'exec', GW_C, 'python', '-c', "import urllib.request as u; u.urlopen(u.Request("
                                    "'http://127.0.0.1:9200/files-test', method='DELETE'))"], capture_output=True, text=True)
        check('the gateway refuses anything but searches', '403' in write_try.stderr)
        held = subprocess.Popen(['docker', 'exec', GW_C, 'python', '-c', """if 1:
            import http.client, time
            c = http.client.HTTPConnection('127.0.0.1', 9200, timeout=70)
            def ask():
                c.request('POST', '/files-*/_search', '{"size":1}', {'Content-Type': 'application/json'})
                r = c.getresponse(); r.read(); return r.status
            ask(); s = c.sock; print('ready', flush=True); time.sleep(5)
            print(ask(), 'same connection' if c.sock is s else 'reconnected')"""], stdout=subprocess.PIPE, text=True)
        held.stdout.readline()
        restart = threading.Thread(target=lambda: sh('docker', 'restart', '-t', '5', ES_C))
        restart.start()
        time.sleep(1); write(A + '/written while the index is down.txt')
        answer = held.communicate()[0].strip()
        until('a search during an index restart waits and is answered', lambda: True if answer == '200 same connection' else answer, 1)
        restart.join()
        until('the indexer survives the restart and catches up', same, 40)
        until('Samba answers after the restart', lambda: finder('kMDItemFSName=="Trip notes.txt"') == ['Trip notes.txt'], 15)

    # A burst of 6,000 files while a folder rename keeps the indexer busy: no event may be lost
    os.makedirs(A + '/burst')
    for n in range(6000):
        write(f'{A}/burst/IMG_{n}.jpg', b'jpg')
        if n in (1000, 3000):
            os.rename(f'{A}/burst', f'{A}/burst2'); os.rename(f'{A}/burst2', f'{A}/burst')
    until('burst of 6,000 files with renames loses nothing', same, 40)
    until('burst files have their final size', lambda: docs()[A + '/burst/IMG_5999.jpg']['filesize'] == 3)
    shutil.rmtree(A + '/burst')
    until('burst delete loses nothing', same, 30)

    # share-c was empty until now, like a locked dataset; unlock it while the indexer runs
    subprocess.run(['mount', '-t', 'tmpfs', 'tmpfs', C], check=True)
    write(C + '/after-unlock.txt')
    until('dataset mounted later is indexed', same, 50)
    write(C + '/live-after-unlock.txt')
    until('dataset mounted later gets live updates', same)

    # Changes while the indexer is down, plus one share that is locked or was moved
    sh('docker', 'rm', '-f', IX_C)
    write(B + '/changed-offline.txt', b'12345'); os.remove(A + '/Shootout.txt'); write(A + '/added-offline.txt')
    start_indexer('index')
    until('rescan catches offline changes', same)
    until('rescan refreshes a changed size', lambda: docs()[B + '/changed-offline.txt']['filesize'] == 5)
    in_b = {p for p in docs() if p.startswith(B + '/')}
    sh('docker', 'rm', '-f', IX_C)
    os.rename(B, S + '/hidden'); os.makedirs(B); os.remove(A + '/added-offline.txt')
    start_indexer('index')
    until('locked share keeps its entries', lambda: 'Skipping it' in logs() and in_b == {p for p in docs() if p.startswith(B + '/')})
    until('other shares are still cleaned up', lambda: A + '/added-offline.txt' not in docs())
    until('scan state names the skipped share',
          lambda: es('/files-test/_mapping')['files-test']['mappings']['_meta'].get('skipped_directories') == [B])
    if failed:
        if a.samba_image:
            print(sh('docker', 'logs', '--tail', '40', SMB_C, check=False))
        print(logs()[-3000:])
finally:
    sh('docker', 'rm', '-f', IX_C, ES_C, SMB_C, GW_C, check=False)
    sh('docker', 'network', 'rm', NET, check=False)
    sh('umount', C, check=False)
    if not os.path.ismount(C):
        shutil.rmtree(S, ignore_errors=True)
print('RESULT', 'FAILED: ' + ', '.join(failed) if failed else 'all passed')
sys.exit(1 if failed else 0)
