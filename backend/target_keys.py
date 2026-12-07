"""Read-only, bounded target-to-source membership check for a completed RIOTX diff."""
import base64
import fnmatch
import hashlib
import hmac
import re
import sqlite3
from contextlib import closing

from redis.cluster import key_slot
from .ingest import client


def values(options, name):
    value = options.get(name, [])
    return value if isinstance(value, list) else [value]


def java_chars(text):
    # Java glob ? matches one UTF-16 code unit.
    data = text.encode('utf-16-be')
    return ''.join(chr((data[i] << 8) | data[i + 1]) for i in range(0,len(data),2))


def glob(pattern):
    # RIOTX include/exclude use hrakaroo GlobPattern. Its wildcards are * and ?,
    # with backslash escapes. Brackets in the input are literal.
    tokens = iter(java_chars(pattern))
    parts = []
    for char in tokens:
        if char == chr(92):
            char = next(tokens, None)
            if char is None:
                raise ValueError('Incomplete glob escape')
            parts.append({'*':'[*]', '?':'[?]', '[':'[[]'}.get(char,char))
        else:
            parts.append('[[]' if char == '[' else char)
    return re.compile(fnmatch.translate(''.join(parts)))


def selection(options):
    includes = [glob(p) for p in values(options, 'key-include')]
    excludes = [glob(p) for p in values(options, 'key-exclude')]
    slots = []
    for value in values(options, 'key-slot'):
        match = re.fullmatch(r'(\d+)(?:-(\d+))?', str(value))
        if not match:
            raise ValueError('Invalid key slot range')
        slots.append((int(match[1]), int(match[2] or match[1])))

    def selected(key):
        if slots and not any(lo <= key_slot(key) <= hi for lo, hi in slots):
            return False
        if not includes and not excludes:
            return True
        # If we cannot reproduce the native string decoder, report incomplete.
        name = java_chars(key.decode('utf-8'))
        return (not includes or any(p.fullmatch(name) for p in includes)) and not any(p.fullmatch(name) for p in excludes)
    return selected


def sample_name(key):
    try:
        return key.decode('utf-8')
    except UnicodeDecodeError:
        return 'base64:' + base64.b64encode(key).decode()


async def inspect_target(source_profile, target_profile, options, cipher, result):
    """Deduplicate actual missing keys on temporary disk. Keep at most ten samples."""
    selected = selection(options)
    source, target = client(source_profile), client(target_profile)
    scan = {'match': options.get('key-pattern') or '*', 'count': 256}
    masked = source_profile.get('mask_keys', True) or target_profile.get('mask_keys', True)
    result.update(count=0, outside_source_type=0, scanned=0, samples=[], masked=masked)

    async def check(keys, seen):
        async with source.pipeline(transaction=False) as pipe:
            for key in keys:
                if options.get('key-type'):
                    pipe.type(key)
                else:
                    pipe.exists(key)
            exists = await pipe.execute()
        for key, present in zip(keys, exists, strict=True):
            if options.get('key-type') and present not in (b'none', options['key-type'].encode()):
                if seen.execute('INSERT OR IGNORE INTO missing VALUES (?)', (key,)).rowcount:
                    result['outside_source_type'] += 1
                continue
            if present and present != b'none':
                continue
            if seen.execute('INSERT OR IGNORE INTO missing VALUES (?)', (key,)).rowcount:
                result['count'] += 1
                if len(result['samples']) < 10:
                    if masked:
                        name = 'key:' + hmac.new(cipher._signing_key, key, hashlib.sha256).hexdigest()[:16]
                    else:
                        preview = key if len(key) <= 256 else key[:253] + b'...'
                        name = cipher.encrypt(preview).decode()
                    result['samples'].append(name)
        result['scanned'] += len(keys)

    try:
        with closing(sqlite3.connect('')) as seen:
            seen.execute('CREATE TABLE missing (key BLOB PRIMARY KEY) WITHOUT ROWID')
            batch = []
            async for key in target.scan_iter(**scan):
                if not selected(key):
                    continue
                # TYPE works on Redis 4 and on proxies without SCAN TYPE.
                if options.get('key-type') and await target.type(key) != options['key-type'].encode():
                    continue
                batch.append(key)
                if len(batch) == 256:
                    await check(batch, seen)
                    batch.clear()
            if batch:
                await check(batch, seen)
        result['status'] = 'COMPLETE'
    finally:
        await source.aclose()
        await target.aclose()
