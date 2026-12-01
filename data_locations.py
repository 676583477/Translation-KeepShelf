"""Portable directory settings and verified relocation of application-owned data."""
import hashlib
import json
import msvcrt
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
import shutil
import tempfile

import local_stores


class Instance:
    """Each desktop process holds one byte; moving requires all other bytes."""
    def __init__(self, root):
        self.file = (root / '.tks-instance').open('a+b')
        for slot in range(64):
            try:
                self.lock(slot, 1)
                self.slot = slot
                return
            except OSError:
                continue
        self.file.close()
        raise OSError('TKS is busy')

    def lock(self, start, count, mode=msvcrt.LK_NBLCK):
        self.file.seek(start)
        msvcrt.locking(self.file.fileno(), mode, count)

    @contextmanager
    def exclusive(self):
        with ExitStack() as stack:
            for start, count in ((0, self.slot), (self.slot + 1, 63 - self.slot)):
                if count:
                    self.lock(start, count)
                    stack.callback(self.lock, start, count, msvcrt.LK_UNLCK)
            yield


def paths(root):
    config = root / 'data-locations.json'
    settings = json.loads(config.read_text(encoding='utf8')) if config.exists() else {}
    result = {k: Path(settings.get(k, default)) for k, default in
              [('local', root/'data'), ('plugin', root/'data'/'Plugin')]}
    for key, path in result.items():
        if key in settings and (not path.is_absolute() or not path.is_dir()):
            raise OSError(f'Data directory unavailable: {path}')
    return result


def plain(path):
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise OSError(f'Linked path: {part}')


def files(folder, kind):
    plain(folder)
    if not folder.exists():
        return []
    if kind == 'plugin':
        selected = list(folder.rglob('*'))
    else:
        selected = [folder/'ui-language', folder/'translator.sqlite']
        for base in (folder, folder/'stores'):
            for name in ('translator.sqlite', *local_stores.FILES):
                if any((base/(name+s)).exists() for s in ('-wal','-shm','-journal')):
                    raise OSError('SQLite journal is active')
        selected.extend(folder/'stores'/n for n in local_stores.FILES)
        selected.extend((folder/'monitor').glob('session-*.json'))
    for path in selected:
        plain(path)
    return sorted(p.relative_to(folder) for p in selected if p.is_file())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def relocate(root, kind, parent):
    locations = paths(root)
    src = locations[kind]
    other = locations['plugin' if kind == 'local' else 'local']
    dest = parent / ('TKS-Data' if kind == 'local' else 'Plugin')
    plain(dest)
    if dest.exists() or any(dest.is_relative_to(p) or p.is_relative_to(dest) for p in (src, other)):
        raise ValueError('请选择其他目录。目标子目录必须尚不存在。')
    members = files(src, kind)
    required = sum((src/p).stat().st_size for p in members)
    if shutil.disk_usage(parent).free < required:
        raise OSError('目标磁盘空间不足')
    config = root/'data-locations.json'
    config_tmp = None
    published = False
    stage = Path(tempfile.mkdtemp(prefix='.tks-move-', dir=parent))
    fingerprint = {}
    try:
        with ExitStack() as handles:
            for rel in members:
                entry = src/rel
                handles.enter_context(local_stores.freeze_legacy(entry))
                out = stage/rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(entry, out)
                fingerprint[rel] = digest(entry)
                if digest(out) != fingerprint[rel]:
                    raise OSError(f'Copy verification failed: {rel}')
            if kind == 'local':
                with local_stores.connection(stage/'stores') as db:
                    local_stores.validate(db)
                    for alias in local_stores.ALIASES:
                        if db.execute(f'PRAGMA {alias}.integrity_check').fetchall()[0][0] != 'ok':
                            raise OSError('Database integrity check failed')
            if files(src, kind) != members:
                raise OSError('Source directory changed')
            settings = json.loads(config.read_text(encoding='utf8')) if config.exists() else {}
            settings[kind] = str(dest)
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=root, delete=False) as f:
                config_tmp = Path(f.name)
                json.dump(settings, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            stage.rename(dest)
            published = True
            config_tmp.replace(config)
    except BaseException:
        shutil.rmtree(dest if published else stage)
        raise
    finally:
        if config_tmp:
            config_tmp.unlink(missing_ok=True)
    remaining = []
    for rel, expected in fingerprint.items():
        try:
            if digest(src/rel) != expected:
                raise OSError('Changed after copy')
            (src/rel).unlink()
        except OSError:
            remaining.append(str(src/rel))
    directories = {src}
    for rel in members:
        directories.update(src/p for p in rel.parents)
    for directory in sorted(directories, key=lambda p: -len(p.parts)):
        try:
            directory.rmdir()
        except OSError:
            pass
    return remaining
