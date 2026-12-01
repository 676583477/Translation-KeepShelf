"""Local store set. Publish a verified sibling directory, never replace originals."""
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
import os
import re
import shutil
import sqlite3
import tempfile
import uuid

ALIASES = ('main', 'sentences', 'ancillary')
FILES = ('terms.sqlite', 'sentences.sqlite', 'settings.sqlite')
BASE = 'src dst original text kind provider model'.split()
OPTIONAL = 'pronunciation pos gloss alternatives'.split()
TRANSLATIONS = ('CREATE TABLE translations(' + ','.join(c+' TEXT NOT NULL' for c in BASE) + ',' +
                ','.join(c+' TEXT' for c in OPTIONAL) + ',PRIMARY KEY(src,dst,original),CHECK(kind IN ({})))')
SETTINGS = 'CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)'
SUGGESTIONS = ('CREATE TABLE suggestions(src TEXT,dst TEXT,original TEXT,english TEXT,purpose TEXT,'
               'full TEXT,initials TEXT,short TEXT,provider TEXT,PRIMARY KEY(src,dst,original,english,purpose))')
STAMP = 'CREATE TABLE store_version(generation TEXT NOT NULL)'
SCHEMAS = ((TRANSLATIONS.format("'term','word'"),), (TRANSLATIONS.format("'sentence'"),), (SETTINGS, SUGGESTIONS))


def require(ok, message):
    if not ok:
        raise sqlite3.DatabaseError(message)


@contextmanager
def connection(folder):
    # mode=rw: a missing member must never become an empty replacement. Rollback
    # journals + file-backed main + FULL sync enable SQLite's multi-file commit.
    paths = [(folder/name).as_uri()+'?mode=rw' for name in FILES]
    with closing(sqlite3.connect(paths[0], uri=True, timeout=120)) as db, db:
        db.row_factory = sqlite3.Row
        for alias, path in zip(ALIASES[1:], paths[1:]):
            db.execute('ATTACH DATABASE ? AS '+alias, (path,))
        for alias in ALIASES:
            require(db.execute(f'PRAGMA {alias}.journal_mode').fetchone()[0]=='delete', 'Unsupported journal mode')
            db.execute(f'PRAGMA {alias}.synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        yield db


def validate(db):
    generations = []
    for alias, schema in zip(ALIASES, SCHEMAS):
        rows = db.execute(f"SELECT sql FROM {alias}.sqlite_schema WHERE name NOT GLOB 'sqlite_*'")
        require({r[0] for r in rows} == {*schema, STAMP}, 'Unexpected split schema')
        rows = db.execute(f'SELECT generation FROM {alias}.store_version').fetchall()
        require(len(rows)==1 and len(rows[0][0])==32, 'Invalid store generation')
        generations.append(rows[0][0])
    require(len(set(generations))==1, 'Mismatched store generations')
    require(not db.execute('SELECT 1 FROM main.translations JOIN sentences.translations USING(src,dst,original) LIMIT 1').fetchone(), 'Conflicting exact keys')


@contextmanager
def freeze_legacy(path):
    # Windows: deny writers and replacement until publication, including older
    # application versions that know nothing about our split-store transaction.
    import ctypes as c
    from ctypes import wintypes as w
    k = c.WinDLL('kernel32', use_last_error=True)
    k.CreateFileW.argtypes = (w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE)
    k.CreateFileW.restype = w.HANDLE
    k.CloseHandle.argtypes = (w.HANDLE,)
    handle = k.CreateFileW(str(path), 0x80000000, 1, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        require(not any(os.path.lexists(str(path)+s) for s in ('-journal','-wal','-shm')),
                'Close the legacy application and recover/checkpoint its journals before migration')
        yield
    finally:
        k.CloseHandle(handle)


def initialize(data):
    folder = data/'stores'
    legacy = data/'translator.sqlite'
    if not folder.exists():
        require(not any(os.path.lexists(str(legacy)+s) for s in ('-journal','-wal','-shm')),
                'Unresolved legacy journal; refusing migration')
        require(not any(os.path.lexists(data/f) for f in FILES), 'Unrecognized split files; refusing to merge')
        # Conservative headroom, not a reservation. SQLite/full or rename errors
        # still abort publication if free space drops during the copy.
        size = sum(f.stat().st_size for f in (legacy, data/'translator.sqlite-wal') if f.is_file())
        if shutil.disk_usage(data).free < 2 * size + (1 << 20):
            raise OSError('Insufficient space for a verified local store copy')
        stage = Path(tempfile.mkdtemp(dir=data, prefix='.stores-pending-'))
        try:
            with freeze_legacy(legacy) if legacy.exists() else nullcontext():
                generation = uuid.uuid4().hex
                for name, schema in zip(FILES, SCHEMAS):
                    with closing(sqlite3.connect(stage/name)) as db, db:
                        for ddl in (*schema, STAMP):
                            db.execute(ddl)
                        db.execute('INSERT INTO store_version VALUES(?)', (generation,))
                with connection(stage) as db:
                    if legacy.exists():
                        migrate(db, legacy)
                    validate(db)
                # Reopen the committed files before publication, not just the write connection.
                with connection(stage) as db:
                    for alias in ALIASES:
                        require(db.execute(f'PRAGMA {alias}.integrity_check').fetchone()[0]=='ok',
                                'Staged database integrity check failed')
                try:
                    stage.rename(folder)  # Windows same-volume, no replace; closed handles.
                except FileExistsError:
                    pass  # Concurrent initializer won; validate its complete set below.
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    with connection(folder) as db:
        validate(db)
    return folder


def migrate(db, legacy):
    db.execute('ATTACH DATABASE ? AS old', (legacy.as_uri()+'?mode=ro&immutable=1',))
    require(db.execute('PRAGMA old.integrity_check').fetchone()[0]=='ok', 'Legacy integrity check failed')
    tables = {(r[0],r[1]) for r in db.execute("SELECT type,name FROM old.sqlite_schema WHERE name NOT GLOB 'sqlite_*'")}
    require(tables == {('table', t) for t in ('translations','settings','suggestions')}, 'Unsupported legacy schema')
    def info(alias, table):
        return {r['name']: (r['type'].upper(),r['notnull'],r['pk'],r['hidden']) for r in db.execute(f'PRAGMA {alias}.table_xinfo({table})')}
    cols = info('old','translations')
    target = info('main','translations')
    require(set(BASE)<=cols.keys()<=target.keys() and all(cols[k]==target[k] for k in cols), 'Unsupported translations schema')
    # Whitelist the actual CREATE definitions as well as the column/PK shape: 
    # table_xinfo alone does not expose collations, CHECKs or foreign keys.
    def ddl_tokens(sql):
        return re.findall(r'\w+|[^\w\s]', sql.lower())
    defs = [c+' TEXT NOT NULL' for c in BASE] + [c+' TEXT' for c in cols if c in OPTIONAL]
    expected = 'CREATE TABLE translations('+','.join(defs)+',PRIMARY KEY(src,dst,original))'
    for t, ddl in [('translations',expected),('settings',SETTINGS),('suggestions',SUGGESTIONS)]:
        sql = db.execute("SELECT sql FROM old.sqlite_schema WHERE type='table' AND name=?",(t,)).fetchone()[0]
        require(ddl_tokens(sql)==ddl_tokens(ddl), 'Unsupported legacy table definition: '+t)
    for t in ('settings','suggestions'):
        require(info('old',t)==info('ancillary',t), 'Unsupported ancillary schema')
    require(not db.execute("SELECT 1 FROM old.translations WHERE kind NOT IN ('word','term','sentence') LIMIT 1").fetchone(), 'Unknown legacy classification')
    def copy(alias, table, names, where=''):
        listing = ','.join(names)
        src = f'SELECT {listing} FROM old.{table} '+where
        dst = f'SELECT {listing} FROM {alias}.{table}'
        db.execute(f'INSERT INTO {alias}.{table}({listing}) '+src)
        require(db.execute('SELECT count(*) FROM ('+src+')').fetchone()[0] == db.execute('SELECT count(*) FROM ('+dst+')').fetchone()[0]
                and not db.execute(src+' EXCEPT '+dst+' LIMIT 1').fetchone(), 'Legacy copy verification failed')
    for alias, predicate in [('main', "kind IN ('word','term')"), ('sentences', "kind='sentence'")]:
        copy(alias,'translations',cols,'WHERE '+predicate)
    for t in ('settings','suggestions'):
        copy('ancillary',t,info('old',t))
