#!/usr/bin/env python3
"""A small HTTP gateway between Samba and Elasticsearch.

Samba keeps one connection open per connected Mac and share. When Elasticsearch restarts, Samba notices only at the next
search, fails it, and macOS then answers "no results" by itself for up to a minute. This gateway stays up while
Elasticsearch restarts: Samba's connections stay open, and a search waits until the index is back.

It also lets only searches through, so programs on the NAS cannot change the index over this address.

It asks for folders first, then short names: the order inside the index holds only within each of its segments.

And when a name search finds nothing, it asks once more for the same letters in the middle of a name.
"""
import asyncio, json, os, re, sys, time

LISTEN = (os.environ.get('LISTEN_HOST', '127.0.0.1'), int(os.environ.get('LISTEN_PORT', '9200')))
UPSTREAM = (os.environ.get('UPSTREAM_HOST', '127.0.0.1'), int(os.environ.get('UPSTREAM_PORT', '9210')))
WAIT_SECONDS = float(os.environ.get('WAIT_SECONDS', '50'))   # Samba gives up after 60
MAX_BODY = 1024 * 1024
ALLOWED = re.compile(r'^(GET|POST) /[A-Za-z0-9*_,.-]+/_search(\?[^ ]*)?$')
# "ikto*" or "file.filename:ikto*" in Samba's query; not text contents, kinds ("video\/*") or other fields
NAME_START = re.compile(r'(^|(?<![:\\])\(|(?<!\\)\s)(?:file\.filename:)?((?:[^\s\\"(){}\[\]:*?/]|\\[^/]){3,}\*)(?=$|[\s)])')

ORDER = ['_score', {'file.is_dir': {'order': 'desc', 'unmapped_type': 'boolean'}},
         {'file.name_len': {'order': 'asc', 'unmapped_type': 'integer'}}, {'path.depth': {'order': 'asc', 'unmapped_type': 'integer'}}]


def folders_first(body):
    """The same search with a stated order, unless it has one"""
    try:
        request = json.loads(body)
        request.setdefault('sort', ORDER)
        return json.dumps(request).encode()
    except (ValueError, AttributeError):
        return body


def middle_of_word(body):
    """The same search for names that contain the letters anywhere, or None if it has no name to look for"""
    try:
        request = json.loads(body)
        found = 0
        for part in request['query']['bool']['must']:
            q = part['query_string']
            q['query'], n = NAME_START.subn(r'\1file.filename:*\2', q['query'])
            found += n
        return json.dumps(request).encode() if found else None
    except (ValueError, KeyError, TypeError):
        return None


def is_empty(answer):
    try:
        return json.loads(answer)['hits']['total']['value'] == 0
    except (ValueError, KeyError, TypeError):
        return False


async def read_message(reader):
    """One HTTP message: (first line, headers, body), or None at the end of the connection"""
    head = await reader.readuntil(b'\r\n\r\n')
    lines = head.decode('latin-1').split('\r\n')
    headers = {}
    for line in lines[1:]:
        if ':' in line:
            name, value = line.split(':', 1)
            headers[name.strip().lower()] = value.strip()
    if headers.get('transfer-encoding', '').lower() == 'chunked':
        body = b''
        while True:
            size = int((await reader.readline()).split(b';')[0], 16)
            body += await reader.readexactly(size)
            await reader.readline()
            if size == 0:
                break
    else:
        body = await reader.readexactly(int(headers.get('content-length', 0)))
    return lines[0], headers, body


async def ask(target, body):
    """Send one search to Elasticsearch, and wait for it if it is not up"""
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        writer = None
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(*UPSTREAM, limit=2 ** 26), 5)
            writer.write(f'{target} HTTP/1.1\r\nHost: elasticsearch\r\nContent-Type: application/json\r\n'
                         f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode() + body)
            await writer.drain()
            first, headers, answer = await asyncio.wait_for(read_message(reader), 60)
            status = int(first.split()[1])
            if status != 503:                  # 503: started, but the index is not loaded yet
                return status, headers.get('content-type', 'application/json'), answer
        except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            pass
        finally:
            if writer:
                writer.close()
        if time.monotonic() > deadline:
            return 503, 'application/json', b'{"error":"the index is not available"}'
        await asyncio.sleep(0.5)


async def serve(reader, writer):
    try:
        while True:
            first, headers, body = await read_message(reader)
            target = first.rsplit(' ', 1)[0]
            if len(body) > MAX_BODY or not ALLOWED.match(target):
                status, kind, answer = 403, 'application/json', b'{"error":"only searches are allowed here"}'
            else:
                body = folders_first(body)
                status, kind, answer = await ask(target, body)
                if status == 200 and is_empty(answer):
                    wider = middle_of_word(body)
                    if wider:
                        second = await ask(target, wider)
                        if second[0] == 200:
                            status, kind, answer = second
            close = headers.get('connection', '').lower() == 'close'
            writer.write(f'HTTP/1.1 {status} {"OK" if status == 200 else "Error"}\r\nContent-Type: {kind}\r\n'
                         f'Content-Length: {len(answer)}\r\n{"Connection: close" + chr(13) + chr(10) if close else ""}\r\n'.encode() + answer)
            await writer.drain()
            if close:
                break
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, ValueError):
        pass
    finally:
        writer.close()


async def main():
    server = await asyncio.start_server(serve, *LISTEN, limit=2 ** 20)
    print(f'gateway {LISTEN[0]}:{LISTEN[1]} -> {UPSTREAM[0]}:{UPSTREAM[1]}', flush=True)
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
