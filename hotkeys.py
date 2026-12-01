"""An opt-in Win32 hotkey for the running TKS instance."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import string
import tempfile
import time
import tkinter as tk
from tkinter import ttk

LABELS = {
    'title': ('快捷键', 'Shortcuts', 'ショートカット'),
    'help': ('点击下框并按下组合键（如 Ctrl+Alt+L）。Tab 切换控件，Esc 取消。', 'Focus the box and press a shortcut (e.g. Ctrl+Alt+L). Tab moves focus; Esc cancels.', '下の欄でキーを同時に押してください（例：Ctrl+Alt+L）。Tab で移動、Esc でキャンセル。'),
    'waiting': ('请再按一个字母、数字或功能键。', 'Now press a letter, digit or function key.', '続けて英字・数字・ファンクションキーを押してください。'),
    'ready': ('可以保存此组合键。', 'Ready to save this shortcut.', 'この組み合わせを保存できます。'),
    'target': ('窗口在前台时：', 'When TKS is in front:', 'ウィンドウが手前にあるとき：'),
    'taskbar': ('最小化到任务栏', 'Minimize to taskbar', 'タスクバーに最小化'),
    'tray': ('隐藏到托盘', 'Hide to tray', 'トレイに格納'),
    'scope': ('再次按下即可唤回窗口。仅在译词库运行时有效。', 'Press again to bring the window back. Only works while TKS is running.', 'もう一度押すとウィンドウを表示します。アプリの実行中のみ有効です。'),
    'clear': ('清除', 'Clear', 'クリア'), 'apply': ('启用并保存', 'Enable and save', '有効にして保存'),
    'invalid': ('请使用 Ctrl 或 Alt，可加 Shift，再加一个字母、数字或 F1–F24。不能使用 F12 或 Alt+F4。', 'Use Ctrl or Alt, optionally Shift, with a letter, digit or F1–F24. F12 and Alt+F4 are unavailable.', 'Ctrl または Alt（Shift も可）と英字・数字・F1～F24 を組み合わせてください。F12、Alt+F4 は使用できません。'),
    'collision': ('快捷键不可用，可能已被占用。请在快捷键设置中选择其他组合，或释放占用后重试。', 'Shortcut unavailable. Choose another combination in Shortcuts, or release it in the other app and retry.', 'ショートカットを登録できません。別の組み合わせにするか、他のアプリで解除して再試行してください。'),
    'write': ('未保存。请检查 data 目录写入权限。', 'Not saved. Check write access to the data folder.', '保存できません。data フォルダーの書き込み権限を確認してください。'),
    'load': ('快捷键设置无效或不可读，请重新设置。', 'Shortcut settings could not be read. Configure the shortcut again.', 'ショートカット設定を読み込めません。再設定してください。'),
}

MODS = {'Ctrl': 2, 'Alt': 1, 'Shift': 4}
KEYS = {k: ord(k) for k in string.ascii_uppercase + string.digits}
KEYS.update({f'F{i}': 0x6f + i for i in range(1, 25) if i != 12})
VK_NAMES = {vk: name for name, vk in KEYS.items()}


def chord(text):
    parts = [p.strip().title() for p in text.split('+')]
    mods, key = parts[:-1], parts[-1].upper()
    if (not {'Ctrl', 'Alt'}.intersection(mods) or len(set(mods)) != len(mods)
            or not set(mods) <= MODS.keys() or key not in KEYS
            or ('Alt' in mods and key == 'F4')):
        raise ValueError('invalid')
    return '+'.join([m for m in MODS if m in mods] + [key]), sum(MODS[m] for m in mods), KEYS[key]


# Message-only STATIC HWND: independent of the Tk frame being hidden/rebuilt.
# The Tk thread pumps its messages. Never enter Tcl from a Win32 callback.
user = C.WinDLL('user32', use_last_error=True)
common = C.WinDLL('comctl32', use_last_error=True)
PROC = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM, C.c_size_t, C.c_size_t)


def _api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


_create = _api(user, 'CreateWindowExW', W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
               C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
_subclass = _api(common, 'SetWindowSubclass', W.BOOL, W.HWND, PROC, C.c_size_t, C.c_size_t)
_next = _api(common, 'DefSubclassProc', C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
_remove = _api(common, 'RemoveWindowSubclass', W.BOOL, W.HWND, PROC, C.c_size_t)
_destroy = _api(user, 'DestroyWindow', W.BOOL, W.HWND)
_register = _api(user, 'RegisterHotKey', W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
_unregister = _api(user, 'UnregisterHotKey', W.BOOL, W.HWND, C.c_int)
_key_state = _api(user, 'GetKeyState', C.c_short, C.c_int)
_foreground = _api(user, 'GetForegroundWindow', W.HWND)
_activate = _api(user, 'SetForegroundWindow', W.BOOL, W.HWND)


class RegistrationError(OSError):
    pass


class Hotkeys:
    def __init__(self, app):
        self.app = app
        self.path = app.engine.data_dir / 'hotkey.json'
        self.name, self.target, self.error = '', 'taskbar', ''
        self.active = self.hwnd = self.timer = None
        self.pending = False
        self.record_current = None
        self.last = -1.0
        self._proc = PROC(self._message)
        try:
            cfg = json.loads(self.path.read_text(encoding='utf-8'))
            name, target = cfg['chord'], cfg['target']
            if not isinstance(name, str) or target not in ('taskbar', 'tray'):
                raise ValueError('invalid')
            self.name, self.target = chord(name)[0] if name else '', target
            if name:
                self.active = self._claim(name)
        except FileNotFoundError:
            pass
        except RegistrationError:
            self.error = 'collision'
        except (OSError, ValueError, KeyError, TypeError):
            self.error = 'load'
        self._arm()
        if self.error and hasattr(app, 'status'):
            app.root.after_idle(lambda: app.status.set(self.text(self.error)) if self.error else None)

    def _message(self, hwnd, msg, wp, lp, ident, data):
        if msg == 0x0312:  # WM_HOTKEY; ignore queued messages from a previous binding.
            if wp == self.active and self.name:
                _, mods, vk = chord(self.name)
                now = time.monotonic()
                if lp == (vk << 16 | mods) and (self.record_current or now - self.last >= .22) and not self.pending:
                    if not self.record_current:
                        self.last = now
                    self.pending = True
            return 0
        return _next(hwnd, msg, wp, lp)

    def _arm(self):
        if self.active and not self.timer:
            self.timer = self.app.root.after(35, self._dispatch)

    def _dispatch(self):
        self.timer = None
        if self.pending and self.active and not self.app.exiting:
            self.pending = False
            if self.record_current:
                self.record_current()
            else:
                self.toggle()
        self._arm()

    def _claim(self, name):
        _, mods, vk = chord(name)
        if not self.hwnd:
            self.hwnd = _create(0, 'STATIC', '', 0, 0, 0, 0, 0, -3, None, None, None)
            if not self.hwnd or not _subclass(self.hwnd, self._proc, 1, 0):
                if self.hwnd:
                    _destroy(self.hwnd); self.hwnd = None
                raise RegistrationError('window')
        ident = 2 if self.active == 1 else 1
        if not _register(self.hwnd, ident, mods | 0x4000, vk):  # MOD_NOREPEAT
            raise RegistrationError(C.get_last_error(), 'RegisterHotKey')
        return ident

    def apply(self, name, target):
        if target not in ('taskbar', 'tray'):
            raise ValueError('invalid')
        name = chord(name)[0] if name.strip() else ''
        old = self.active
        new = (old if name == self.name and old else self._claim(name)) if name else None
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                temp = Path(f.name)
                f.write(json.dumps({'chord': name, 'target': target}).encode('ascii'))
            os.replace(temp, self.path)
        except OSError:
            if new and new != old:
                _unregister(self.hwnd, new)
            raise
        finally:
            if temp:
                temp.unlink(missing_ok=True)
        if old and new != old:
            _unregister(self.hwnd, old)
        self.active, self.name, self.target, self.error = new, name, target, ''
        self.pending = False
        self._arm()

    def toggle(self):
        root = self.app.root
        dialog = self.app.dialog
        modal = dialog if dialog and dialog.winfo_exists() else None
        def frame(w): return int(w.tk.call('wm', 'frame', w._w), 16)
        if not modal and root.state() not in ('withdrawn', 'iconic') and _foreground() == frame(root):
            if self.target == 'tray':
                self.app.hide_to_tray()  # app verifies Explorer accepted the icon before withdraw
            else:
                root.iconify()
        else:
            self.app.restore()
            window = modal or root
            window.lift()
            _activate(frame(window))

    def text(self, key):
        return LABELS[key][{'en': 1, 'ja': 2}.get(self.app.locale, 0)]

    def center_settings(self, dialog):
        # Work in one Win32 coordinate space, including both title bars and
        # borders. Tk geometry strings interpret negative offsets from the right.
        class MonitorInfo(C.Structure):
            _fields_ = [('size', W.DWORD), ('monitor', W.RECT), ('work', W.RECT), ('flags', W.DWORD)]
        frame = lambda w: W.HWND(int(w.tk.call('wm','frame',w._w), 16))
        owner, child = frame(self.app.root), frame(dialog)
        monitor = _api(user, 'MonitorFromWindow', W.HANDLE, W.HWND, W.DWORD)(owner, 2)
        info = MonitorInfo(); info.size = C.sizeof(info)
        parent, rect = W.RECT(), W.RECT()
        if (user.GetMonitorInfoW(W.HANDLE(monitor), C.byref(info)) and
                user.GetWindowRect(owner, C.byref(parent)) and user.GetWindowRect(child, C.byref(rect))):
            def coord(lo, hi, size, start, stop):
                return max(start, min((lo + hi - size)//2, stop - size))
            x = coord(parent.left,parent.right,rect.right-rect.left,info.work.left,info.work.right)
            y = coord(parent.top,parent.bottom,rect.bottom-rect.top,info.work.top,info.work.bottom)
            user.SetWindowPos(child,None,x,y,0,0,0x15)  # no size/z-order/activation change

    def settings(self):
        d = self.app.popup('快捷键')
        if not d:
            return
        d.attributes('-alpha', 0)
        t = self.text
        d.title(t('title'))
        f = ttk.Frame(d, padding=14); f.pack(fill='both')
        ttk.Label(f, text=t('help'), wraplength=360).pack(anchor='w')
        name = tk.StringVar(d, self.name); target = tk.StringVar(d, self.target)
        entry = ttk.Entry(f, textvariable=name, state='readonly', takefocus=True, width=32); entry.pack(fill='x', pady=6)
        ttk.Label(f, text=t('target')).pack(anchor='w')
        for key in ('taskbar', 'tray'):
            ttk.Radiobutton(f, variable=target, value=key, text=t(key)).pack(anchor='w')
        note = tk.StringVar(d, t(self.error) if self.error else t('scope'))
        ttk.Label(f, textvariable=note, wraplength=360).pack(anchor='w', pady=6)
        buttons = ttk.Frame(f); buttons.pack(fill='x')
        def save(clear=False):
            try:
                if not clear and not name.get().strip():
                    raise ValueError('empty')
                self.apply('' if clear else name.get(), target.get())
            except ValueError:
                note.set(t('invalid'))
            except RegistrationError:
                note.set(t('collision'))
            except OSError:
                note.set(t('write'))
            else:
                d.destroy()
        ttk.Button(buttons, text=t('clear'), command=lambda: save(True)).pack(side='left')
        apply_button = ttk.Button(buttons, text=t('apply'), command=save)
        apply_button.pack(side='right')
        if not self.name:
            apply_button.state(['disabled'])

        def preview(value, status):
            name.set(value)
            note.set(t(status))
            apply_button.state(['!disabled' if status == 'ready' else 'disabled'])

        def record(event):
            if event.keysym in ('Tab', 'ISO_Left_Tab', 'Escape'):
                return  # let Tk navigate or cancel
            self.pending = False
            # Windows Tk: AltMask = 0x20000. Mod1 (0x8) is Num Lock, not Alt.
            bits = {'Ctrl': 0x4, 'Alt': 0x20000, 'Shift': 0x1}
            modifier = {'Control_L': 'Ctrl', 'Control_R': 'Ctrl', 'Alt_L': 'Alt',
                        'Alt_R': 'Alt', 'Shift_L': 'Shift', 'Shift_R': 'Shift'}.get(event.keysym)
            parts = [m for m in bits if event.state & bits[m] or m == modifier]
            # Tk omits the Windows keys from event.state. Do not silently save
            # a weaker shortcut; read only this GUI thread's queued key state.
            if _key_state(0x5b) < 0 or _key_state(0x5c) < 0:
                parts.insert(0, 'Win')
            if modifier:
                preview('+'.join(parts), 'waiting')
            else:
                # VK, not the translated character: Shift+1 is still the 1 key.
                key = VK_NAMES.get(event.keycode, event.keysym)
                value = '+'.join(parts + [key])
                try:
                    canonical, _, _ = chord(value)
                except ValueError:
                    preview(value, 'invalid')
                else:
                    preview(canonical, 'ready')
            return 'break'

        def current():
            if d.focus_get() == entry:
                preview(self.name, 'ready')

        def end(event):
            if event.widget == d:
                self.record_current = None
                self.pending = False

        # Keep the OS claim throughout editing. Its WM_HOTKEY is a recording,
        # never a window toggle. _dispatch handles it outside the native callback.
        self.pending = False
        self.record_current = current
        d.bind('<Destroy>', end, add='+')
        d.bind('<Escape>', lambda event: d.destroy())
        entry.bind('<KeyPress>', record)
        d.update_idletasks()
        self.center_settings(d)
        d.attributes('-alpha', 1)
        entry.focus_set()

    def close(self):
        self.pending = False
        if self.timer:
            self.app.root.after_cancel(self.timer); self.timer = None
        if self.active:
            _unregister(self.hwnd, self.active); self.active = None
        if self.hwnd:
            _remove(self.hwnd, self._proc, 1)
            _destroy(self.hwnd); self.hwnd = None
