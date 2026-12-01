"""Opt-in, process-local measurement. Only fixed enums, durations and token counts reach disk."""
from contextvars import ContextVar
from datetime import datetime
import json
from threading import RLock
from time import perf_counter
from uuid import uuid4

LIMIT = 8
SECONDS = 600
_active = ContextVar('tks_stage', default=None)
GUIDE = {
    'operations': '按有效翻译点击顺序记录，translation 为翻译，abbreviations 为命名/缩写；null 表示未执行。',
    'click_to_render_ms': '从按钮处理开始至 Tk 处理完结果或错误提示的空闲重绘，单位毫秒；非显示器实际出光时间。未完成为 null。',
    'elapsed_ms': '该阶段工作线程耗时（含 SQLite、服务调用及保存），不含界面排队。',
    'source': 'sqlite 为引擎精确命中；composed 为本地组词候选（Local compound candidate / ローカル複合語候補），零翻译请求；cloud 为执行服务路径；null 为无法判定。',
    'requests': '该阶段每调用一次 HTTPS transport.request 记一项（含发送失败，不等于已计费）；空数组表示零次。',
    'tokens': 'input_tokens / output_tokens / total_tokens 分别为服务返回的输入、输出和合计；null 为未知，0 为明确返回零。合计不估算。',
    'status': 'ok 成功；failed 失败；partial 译文成功但缩写失败；stale 输入已变未显示；unfinished 截止或退出时未完成。',
    'stop': 'active 记录中；limit 满 8 次；timeout 满 10 分钟；exit 本进程退出。普通启动不记录。',
}


def elapsed(start):
    return round((perf_counter() - start) * 1000, 3)


class Session:
    def __init__(self, data):
        self.lock = RLock()
        self.rows = []
        self.stop = 'active'
        self.deadline = perf_counter() + SECONDS
        folder = data / 'monitor'
        folder.mkdir(exist_ok=True, parents=True)
        self.path = folder / ('session-' + datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid4().hex + '.json')
        self.save()

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        try:
            tmp.write_text(json.dumps({'字段说明': GUIDE, 'stop': self.stop, 'operations': self.rows}, ensure_ascii=False, indent=2), encoding='utf8')
            tmp.replace(self.path)
        except OSError:
            # Diagnostics must not interrupt normal translation on a full/read-only disk.
            self.stop = 'io_error'

    def begin(self, start):
        if start >= self.deadline:
            self.close('timeout')
        if self.stop != 'active' or len(self.rows) >= LIMIT:
            return None
        row = dict(status='unfinished', click_to_render_ms=None, translation=None, abbreviations=None)
        self.rows.append(row)
        return Operation(self, row, start)

    def close(self, reason):
        with self.lock:
            if self.stop == 'active':
                self.stop = reason
                self.save()


class Operation:
    def __init__(self, session, row, start):
        self.session, self.row, self.start = session, row, start

    def run(self, name, fn, *args, **kwargs):
        stage = dict(status='unfinished', source=None, elapsed_ms=None, requests=[])
        with self.session.lock:
            self.row[name] = stage
        start = perf_counter()
        token = _active.set((self.session.lock, stage))
        try:
            result = fn(*args, **kwargs)
            with self.session.lock:
                stage.update(status='ok', source={'exact':'sqlite', 'api':'cloud', 'composed':'composed', 'external_local':'external_local'}.get(result.get('source')))
            return result
        except Exception:
            with self.session.lock:
                stage['status'] = 'failed'
            raise
        finally:
            _active.reset(token)
            with self.session.lock:
                stage['elapsed_ms'] = elapsed(start)

    def rendered(self, status):
        with self.session.lock:
            if self.session.stop != 'active':
                return
            self.row.update(status=status, click_to_render_ms=elapsed(self.start))
            if perf_counter() >= self.session.deadline:
                self.session.close('timeout')
            elif len(self.session.rows) == LIMIT:
                self.session.close('limit')
            else:
                self.session.save()


def sending():
    active = _active.get()
    if active:
        lock, stage = active
        usage = dict(input_tokens=None, output_tokens=None, total_tokens=None)
        with lock:
            stage['requests'].append(usage)
            stage['source'] = 'cloud'
        return lock, usage


def returned(ticket, data):
    if not ticket or not isinstance(data, dict):
        return
    usage = data.get('usage') or data.get('usageMetadata')
    if not isinstance(usage, dict):
        return
    lock, counts = ticket
    with lock:
        for key, aliases in [('input_tokens', ('prompt_tokens','input_tokens','promptTokenCount')), ('output_tokens', ('completion_tokens','output_tokens','candidatesTokenCount')), ('total_tokens', ('total_tokens','totalTokenCount'))]:
            for alias in aliases:
                n = usage.get(alias)
                if type(n) is int and 0 <= n <= 2**63-1:
                    counts[key] = n
                    break
