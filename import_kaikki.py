"""Convert Chinese Wiktionary Kaikki JSON Lines to an indexed TKS dictionary."""
import gzip
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory

def build(source, output, receipt):
    if output.exists():
        raise FileExistsError(output)
    meta = json.loads(receipt.read_text(encoding='utf8'))
    with source.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != meta['sha256']:
            raise ValueError('Source SHA-256 mismatch')
    with TemporaryDirectory() as tmp:
        staged = Path(tmp)/'kaikki.sqlite'
        with closing(sqlite3.connect(staged)) as db:
            db.executescript("""CREATE TABLE senses(lang TEXT,word TEXT,pos TEXT,meaning TEXT);
                CREATE TABLE counts(lang TEXT PRIMARY KEY,heads INTEGER);
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
                PRAGMA user_version=1;""")
            with gzip.open(source,'rb') as stream:
                for count,line in enumerate(stream, 1):
                    row=json.loads(line)
                    lang=row.get('lang_code')
                    word=row.get('word')
                    if lang not in ('ja','ko') or not isinstance(word,str) or not word.strip():
                        continue
                    for sense in row.get('senses',[]):
                        # A gloss chain describes one sense, from general to specific.
                        parts=[s.strip() for s in sense.get('glosses',[]) if isinstance(s,str) and s.strip()]
                        if parts:
                            db.execute('INSERT INTO senses VALUES(?,?,?,?)',(lang,word,row.get('pos'), '；'.join(dict.fromkeys(parts))))
            if count != meta['records']:
                raise ValueError('Unexpected source record count')
            db.execute('CREATE INDEX by_word ON senses(lang,word)')
            db.execute('INSERT INTO counts SELECT lang,count(distinct word) FROM senses GROUP BY lang')
            db.executemany('INSERT INTO metadata VALUES(?,?)',[(k,meta[k]) for k in ('source','page','sha256','last_modified')]+[('edition','zhwiktionary'),('attribution','Wiktionary contributors; extracted by Wiktextract / Kaikki.org')])
            db.commit()
            assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
            print(db.execute('SELECT * FROM counts').fetchall(),flush=True)
        output.parent.mkdir(parents=True,exist_ok=True)
        staged.rename(output)

if __name__=='__main__':
    build(*(Path(x) for x in sys.argv[1:]))
