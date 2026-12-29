#!/usr/bin/env python3
"""Which of Samba's searches the gateway widens to the middle of a name. The queries are what Samba 4.22 really sends."""
import importlib.util, json, os, sys

spec = importlib.util.spec_from_file_location('gateway', os.path.join(os.path.dirname(os.path.abspath(__file__)), '../indexer/gateway.py'))
gateway = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gateway)
failed = 0
for query, want in (
        ('ikto* OR content:ikto*', 'file.filename:*ikto* OR content:ikto*'),
        ('(file.filename:trip*) AND (file.filename:notes*)', '(file.filename:*trip*) AND (file.filename:*notes*)'),
        ('trip\\ note* OR content:trip\\ note*', 'file.filename:*trip\\ note* OR content:trip\\ note*'),
        ('(file.filename:ikto*) AND (file.content_type:(video\\/*))', '(file.filename:*ikto*) AND (file.content_type:(video\\/*))'),
        ('(file.filename:hyper*) AND (file.filesize:{4000 TO *})', '(file.filename:*hyper*) AND (file.filesize:{4000 TO *})'),
        ('file.filename:*ikto*', None), ('file.filename:ab*', None), ('file.filename:exact.jpg', None), ('file.tags:red*', None),
        ('file.content_type:(image\\/* OR video\\/*)', None)):
    wider = gateway.middle_of_word(json.dumps({'query': {'bool': {'must': [{'query_string': {'query': query}}]}}}).encode())
    got = wider and json.loads(wider)['query']['bool']['must'][0]['query_string']['query']
    ok = got == want
    failed += not ok
    print('PASS' if ok else 'FAIL', query, '' if ok else f'-> {got}')
asked = json.loads(gateway.folders_first(b'{"query":{"match_all":{}},"size":50}'))
failed += asked['sort'] != gateway.ORDER or asked['size'] != 50 or gateway.folders_first(b'{"sort": ["x"]}') != b'{"sort": ["x"]}'
failed += any(gateway.folders_first(body) != body for body in (b'', b'no json', b'[]'))
for body in (b'', b'no json', b'[]', b'{"query":{"match_all":{}}}'):
    failed += gateway.middle_of_word(body) is not None or gateway.is_empty(body)
sys.exit(1 if failed else 0)
