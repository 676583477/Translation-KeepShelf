"""Portable translation memory. Provider callbacks make at most one request."""
import local_stores
import sqlite3
from contextlib import closing
from concurrent.futures import Future
import json
import re
from pathlib import Path
from threading import Lock


_pending = {}
_lock = Lock()
_READINGS = {'en': 'General American IPA', 'ja': 'Hepburn rōmaji', 'zh': 'tone-marked Hanyu Pinyin'}


_POS = ('noun', 'verb', 'adjective', 'adverb', 'pronoun', 'preposition', 'conjunction',
        'interjection', 'numeral', 'particle', 'phrase', 'other')


def _optional_text(value):
    return (value.strip() or None) if isinstance(value, str) else None


def localized_glosses(value):
    if not isinstance(value, dict):
        return {}
    patterns = {'zh': r'[一-鿿]', 'en': r'[a-zA-Z]', 'ja': r'[ぁ-ヿ一-鿿]'}
    return {lang: text for lang, pattern in patterns.items()
            if (text := _optional_text(value.get(lang))) and re.search(pattern, text)
            and not (lang == 'zh' and re.search(r'[ぁ-ヿ]', text))}


def _share(key, operation):
    """Join identical in-progress operations, including their exceptions."""
    with _lock:
        owner = key not in _pending
        future = _pending.setdefault(key, Future())
    if not owner:
        return future.result().copy()
    try:
        result = operation()
        future.set_result(result)
        return result.copy()
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _lock:
            del _pending[key]


_CLAUSE_WORDS = frozenset('我 你 您 他 她 它 我们 你们 他们 她们 它们 是 有 在 了 着 过 吗 呢 吧 啊 的 得 地 很 不 没'.split())


def _compound(db, text, src, dst):
    # Only short, uninterrupted Han inputs. Never normalize punctuation, search
    # memory by substring, or use another language pair to fill a gap.
    if src != 'zh' or dst == src or not re.fullmatch(r'[\u3400-\u4dbf\u4e00-\u9fff]{2,8}', text):
        return None
    n = len(text)
    pieces = sorted({text[i:j] for i in range(n) for j in range(i + 1, n + 1)} - {text})
    slots = ','.join('?' for _ in pieces)
    rows = db.execute(f'SELECT original,text,pos FROM translations WHERE src=? AND dst=? '
                      f"AND original IN ({slots}) AND kind IN ('term','word')", (src, dst, *pieces))
    words = {row['original']: row for row in rows if row['text'].strip()}
    # Count complete covers up to two; even a second cover with different
    # boundaries is too ambiguous. At most eight characters and 35 indexed keys.
    covers = [[] for _ in range(n + 1)]
    covers[0] = [()]
    for end in range(1, n + 1):
        for start in range(end):
            word = text[start:end]
            if word in words:
                covers[end].extend(path + (word,) for path in covers[start])
                if len(covers[end]) >= 2:
                    covers[end] = covers[end][:2]
                    break
    if len(covers[n]) == 1 and len(covers[n][0]) <= 3:
        parts, = covers[n]
        # Restrict to noun-like heads and lexical modifiers, rather than joining
        # a subject and predicate. Legacy term records may not carry a POS.
        if any(words[w]['pos'] not in (None, '', 'noun', 'adjective', 'numeral')
               or w in _CLAUSE_WORDS for w in parts):
            return None
        if words[parts[-1]]['pos'] not in (None, '', 'noun'):
            return None
        joiner = '' if dst in ('ja', 'th') else ' '
        return dict(text=joiner.join(words[w]['text'].strip() for w in parts),
                    kind='term', source='composed')


class ExtraDictionary:
    """Read a single known data format. Never import or execute Plugin contents."""
    row = re.compile(r'(\S+) (\S+) \[([^\[\]]+)\] /(.+)/')

    def __init__(self, data):
        self.plugin = data
        self.path = self.plugin / 'CC-CEDICT' / 'cedict.u8'
        self.kaikki = data / 'Kaikki' / 'kaikki.sqlite'
        self.directions = {}
        self.lock = Lock()
        self.snapshot = (None, 0, {})

    def signature(self):
        return self.file_stamp(self.path), self.file_stamp(self.kaikki)

    @staticmethod
    def file_stamp(path):
        try:
            s = path.stat()
            return s.st_ino, s.st_mtime_ns, s.st_size
        except OSError:
            return None

    def refresh(self, force=False):
        with self.lock:
            sig = self.signature()
            if not force and sig == self.snapshot[0]:
                return self.snapshot[1]
            words, count = {}, 0
            try:
                if sig[0] and 0 < sig[0][2] <= 64 * 1024 * 1024 and self.path.is_file():
                    with self.path.open(encoding='utf-8-sig') as f:
                        for line in f:
                            line = line.strip()
                            if not line or line.startswith('#'):
                                continue
                            match = self.row.fullmatch(line)
                            if not match:
                                raise ValueError('Not CC-CEDICT V1')
                            trad, simp, _, body = match.groups()
                            senses = [s.strip() for s in body.split('/')]
                            if not all(senses):
                                raise ValueError('Empty sense')
                            for head in {trad, simp}:
                                values = words.setdefault(head, [])
                                values.extend(s for s in senses if s not in values)
                            count += 1
                if self.signature() != sig:
                    raise ValueError('File changed during validation')
            except (OSError, ValueError):
                words, count = {}, 0
            directions = {('zh','en'): count} if count else {}
            if sig[1]:
                try:
                    with closing(self.open_kaikki()) as db:
                        if db.execute('PRAGMA user_version').fetchone() == (1,) and db.execute(
                            "SELECT value FROM metadata WHERE key='edition'").fetchone() == ('zhwiktionary',):
                            db.execute('SELECT meaning,pos FROM senses INDEXED BY by_word WHERE lang=? AND word=? LIMIT 1', ('ja',''))
                            for lang, heads in db.execute('SELECT lang,heads FROM counts LIMIT 3'):
                                if lang in ('ja','ko') and isinstance(heads,int) and heads > 0:
                                    directions[lang,'zh'] = heads
                except sqlite3.Error:
                    pass
            self.directions = directions
            count = sum(directions.values())
            self.snapshot = sig, count, words
            return count

    def open_kaikki(self):
        db = sqlite3.connect(self.kaikki.as_uri() + '?mode=ro', uri=True)
        db.execute('PRAGMA trusted_schema=OFF')
        return db

    def lookup(self, text, src='zh', dst='en'):
        self.refresh()
        if (src,dst) not in self.directions:
            return None
        if src in ('ja','ko'):
            try:
                with closing(self.open_kaikki()) as db:
                    rows = db.execute('SELECT meaning,pos FROM senses WHERE lang=? AND word=? ORDER BY rowid', (src,text))
                    meanings = {}
                    for meaning, pos in rows:
                        canonical = {'adj':'adjective','adv':'adverb','num':'numeral','prep':'preposition',
                                     'pron':'pronoun','conj':'conjunction','intj':'interjection'}.get(pos,pos)
                        item = dict(text=meaning)
                        if canonical in _POS:
                            item['pos'] = canonical
                        meanings.setdefault(meaning,item)
                items = list(meanings.values())
                if items:
                    return dict(items[0], alternatives=items[1:], source='external_local', dictionary='Kaikki', kind='term')
            except sqlite3.Error:
                pass
            return None
        sig, _, words = self.snapshot
        senses = words.get(text) if sig and self.signature() == sig else None
        if senses:
            return dict(text=senses[0], alternatives=[dict(text=s) for s in senses[1:]],
                        source='external_local', dictionary='CC-CEDICT', kind='term')


class Engine:
    def __init__(self, root: Path):
        import data_locations
        self.root = Path(root).resolve()
        locations = data_locations.paths(self.root)
        self.data_dir = locations['local']
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.extra = ExtraDictionary(locations['plugin'])
        self.stores = local_stores.initialize(self.data_dir)
        self.terms_db, self.sentences_db, self.settings_db = (self.stores/n for n in local_stores.FILES)

    def _transaction(self):
        return local_stores.connection(self.stores)

    @staticmethod
    def _exact(db, key):
        fields = 'text,kind,provider,model,pronunciation,pos,gloss,alternatives'
        where = ' WHERE src=? AND dst=? AND original=?'
        rows = db.execute('SELECT '+fields+' FROM main.translations'+where+' UNION ALL SELECT '+fields+
                          ' FROM sentences.translations'+where, (*key,*key)).fetchall()
        local_stores.require(len(rows)<=1, 'Conflicting exact keys')
        return rows[0] if rows else None

    def suggest(self, text, src, dst, translation_dict, purpose, provider, model, call):
        key = self.stores, 'suggest', src, dst, text, translation_dict['text'], purpose, provider, model
        return _share(key, lambda: self._suggest(text, src, dst, translation_dict, purpose, provider, model, call))

    def _suggest(self, text, src, dst, translation_dict, purpose, provider, model, call):
        if dst != 'en' or purpose not in ('folder', 'file', 'person'):
            raise ValueError('Suggestions require an English target and a valid purpose')
        with self._transaction() as db:
            original = self._exact(db, (src, dst, text))
            english = translation_dict['text']
            if not original or original['text'] != english:
                raise ValueError('Translation has changed; translate again before requesting suggestions')
            key = src, dst, text, english, purpose
            row = db.execute('SELECT full,initials,short,provider FROM suggestions WHERE src=? AND dst=? AND original=? AND english=? AND purpose=?', key).fetchone()
            if row:
                return dict(row, source='exact')
            prompt = ('Suggest an English name for the specified purpose. Return JSON strings: full, initials, short. Input: ' +
                      json.dumps(dict(original=text, english=english, purpose=purpose), ensure_ascii=False))
            response = call(prompt)
            values = [response[k] for k in ('full', 'initials', 'short')]
            if any(not isinstance(v, str) or not v.strip() for v in values):
                raise ValueError('Invalid suggestion response')
            db.execute('INSERT INTO suggestions VALUES(?,?,?,?,?,?,?,?,?)', (*key, *values, provider))
            return dict(full=values[0], initials=values[1], short=values[2], provider=provider, source='api')

    def get_setting(self, key, default=None):
        with self._transaction() as db:
            row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        with self._transaction() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, json.dumps(value, allow_nan=False)))

    def translate(self, text, src, dst, provider, model, call, force=False, extra=False):
        key = self.stores, 'translate', src, dst, text, provider, model, force, extra
        return _share(key, lambda: self._translate(text, src, dst, provider, model, call, force, extra))

    def _translate(self, text, src, dst, provider, model, call, force, extra):
        key = src, dst, text
        with self._transaction() as db:
            row = self._exact(db, key)
            history = []
            if row:
                cached = dict(row)
                if isinstance(cached.get('gloss'), str) and cached['gloss'].startswith('{'):
                    try:
                        decoded = json.loads(cached['gloss'])
                    except ValueError:
                        decoded = None
                    if isinstance(decoded, dict):
                        cached['gloss'] = localized_glosses(decoded)
                history = json.loads(cached.pop('alternatives') or '[]')
                if not cached['pronunciation'] or dst not in _READINGS:
                    del cached['pronunciation']
                cached = {k: v for k, v in cached.items() if v is not None}
                if not force:
                    if history:
                        cached['alternatives'] = history
                    return dict(cached, source='exact')
            elif not force:
                candidate = _compound(db, text, src, dst)
                if candidate:
                    return candidate
                if extra:
                    hit = self.extra.lookup(text, src, dst)
                    if hit:
                        return hit
            schema = {'text': 'translation', 'kind': 'term or sentence',
                      'pos': 'For terms only: choose the part of speech of the translated wording '
                             'in its intended sense, not a default noun label. Omit for sentences. '
                             'Allowed values: ' + ', '.join(_POS),
                      'gloss': {'zh': 'Brief explanation of this sense in Simplified Chinese',
                                'en': 'The same explanation in English',
                                'ja': 'The same explanation in Japanese'}}
            if dst in _READINGS:
                schema['pronunciation'] = 'reading of the translated text in ' + _READINGS[dst]
            prompt = ('Translate the input from the source language into the target language. '
                      'Decide from its meaning whether it is a term or sentence. Return JSON only: ' +
                      json.dumps(schema, ensure_ascii=False) + '. Input: ' +
                      json.dumps(dict(source=src, target=dst, input=text), ensure_ascii=False))
            result = call(prompt)
            value, kind = result['text'], result['kind']
            if not isinstance(value, str) or not value.strip() or kind not in ('term', 'sentence'):
                raise ValueError('Invalid translation response')
            reading = result.get('pronunciation') if dst in _READINGS else None
            reading = _optional_text(reading)
            pos = (_optional_text(result.get('pos')) or '').lower()
            pos = pos if kind == 'term' and pos in _POS else None
            gloss = localized_glosses(result.get('gloss'))
            previous = next((item for item in ([cached] if row else []) + history
                             if item.get('text') == value and item.get('pos') == pos
                             and isinstance(item.get('gloss'), dict)), {})
            gloss = {**previous.get('gloss', {}), **gloss} or _optional_text(result.get('gloss'))
            stored_gloss = json.dumps(gloss, ensure_ascii=False) if isinstance(gloss, dict) else gloss
            if row and cached['text'] != value:
                history = [cached] + [entry for entry in history if entry['text'] != value]
            target, other = ('sentences', 'main') if kind == 'sentence' else ('main', 'sentences')
            db.execute(f'DELETE FROM {other}.translations WHERE src=? AND dst=? AND original=?', key)
            db.execute(f'''INSERT OR REPLACE INTO {target}.translations(src,dst,original,text,kind,provider,model,pronunciation,pos,gloss,alternatives)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?)''', (*key, value, kind, provider, model, reading, pos, stored_gloss,
                                                        json.dumps(history, ensure_ascii=False) if history else None))
            translated = dict(text=value, kind=kind, provider=provider, model=model, source='api')
            translated.update({k: v for k, v in dict(pronunciation=reading, pos=pos, gloss=gloss).items()
                               if v is not None})
            if history:
                translated['alternatives'] = history
            return translated
