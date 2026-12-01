"""译词库（TKS） — portable Tk desktop client."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import os
import tempfile
import i18n
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import data_locations

import services
import translation_monitor as monitor
from time import perf_counter
from engine import Engine
from app_info import VERSION

APP_DIR = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
LANG = dict(en='英语', ja='日语', ko='韩语', fr='法语', de='德语', es='西班牙语',
            it='意大利语', pt='葡萄牙语', ru='俄语', ar='阿拉伯语', th='泰语', vi='越南语')
USES = {'文件夹': 'folder', '文件': 'file', '人物': 'person'}
SOURCES = {'api': 'API', 'exact': '本地精确命中', 'composed': '本地组词候选', 'near': '本地近似命中（可重译纠正）', 'cache': '本地记录'}

def source_style(source, retained=False):
    if retained:
        return 'Hint.TLabel'
    if source in ('exact', 'composed', 'near', 'cache'):
        return 'Local.Hint.TLabel'
    return {'external_local':'Extra.Hint.TLabel', 'api':'Api.Hint.TLabel'}.get(source, 'Hint.TLabel')


class APIUnavailable(Exception):
    """The selected provider could not be configured or contacted."""


def read_locale(directory):
    try:
        value = (directory/'ui-language').read_text(encoding='ascii').strip()
    except (OSError, UnicodeError):
        return 'zh'
    return value if value in i18n.LOCALES else 'zh'


def combo(parent, variable, values, width=10, command=None):
    w = ttk.Combobox(parent, textvariable=variable, values=list(values), width=width, state='readonly')
    if command:
        w.bind('<<ComboboxSelected>>', lambda e: command())
    # Native selection is applied after the popdown callback. Leave focus and
    # the class key bindings intact; only clear the transient text range.
    def clear(event):
        w.after_idle(lambda: w.selection_clear() if w.winfo_exists() else None)
    for sequence in ('<<ComboboxSelected>>','<FocusOut>','<FocusIn>'):
        w.bind(sequence, clear, add='+')
    return w


def picker(parent, variable, width, command, values=(), style='R5.TCombobox'):
    # Retain the native combobox popdown, selection and accessibility bindings.
    w = combo(parent, variable, values, width, command)
    w.configure(style=style, justify='center', takefocus=True)
    w.bind('<Enter>', lambda e: w.state(['user1']), add='+')
    w.bind('<Leave>', lambda e: w.state(['!user1']), add='+')
    def open_list(event):
        if not w.instate(['disabled']):
            w.tk.call('ttk::combobox::Post', w._w)
        return 'break'
    for sequence in ('<Return>', '<space>'):
        w.bind(sequence, open_list)
    return w


def apply_caption(window, dark):
    if sys.platform != 'win32' or not window.winfo_exists():
        return
    try:
        hwnd = wintypes.HWND(int(window.tk.call('wm', 'frame', window._w), 16))
        setter = ctypes.windll.dwmapi.DwmSetWindowAttribute
        # Older Windows builds can reject individual attributes. The system
        # caption remains functional without a custom/decorated title bar.
        for attr, color in ((20, int(dark)), (35, 0x2c2119 if dark else 0xf5ede6),
                            (36, 0xffffff if dark else 0)):
            value = wintypes.DWORD(color)
            setter(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError, ValueError, tk.TclError):
        pass


def left(w, pad=4):
    w.pack(side='left', padx=(0, pad))
    return w


class App:
    def __init__(self, root, engine):
        self.root, self.engine = root, engine
        self.monitor = None
        if '--monitor-once' in sys.argv[1:]:
            try:
                self.monitor = monitor.Session(engine.data_dir)
            except OSError:
                pass  # Optional diagnostics must not prevent translation.
            if self.monitor:
                root.after(monitor.SECONDS * 1000, self.monitor.close, 'timeout')
        self.locale = read_locale(engine.data_dir)
        root.title(self.t('译词库（TKS）'))
        root.geometry('860x690')
        root.minsize(460, 360)
        self.events = queue.Queue()
        self.busy = False
        self.result = self.name_result = None
        self.tray = None
        self.exiting = False
        self.dialog = None
        self.keys = {}
        self.ico = APP_DIR/'app.ico'
        if self.ico.is_file():
            try:
                root.iconbitmap(str(self.ico))
            except tk.TclError:
                pass
        saved = engine.get_setting('ui', {}) or {}
        var = tk.StringVar
        self.favorites = [c for c in saved.get('favorites', ['en', 'ja', 'ko']) if c in LANG]
        lang = saved.get('language', 'en')
        lang = lang if lang in self.favorites else next(iter(self.favorites), '')
        self.lang = var(value=self.t(LANG.get(lang, '')))
        self.reverse = bool(saved.get('reverse', False))
        provider = saved.get('provider', 'DeepSeek')
        self.provider = var(
            value=provider if provider in services.ENDPOINTS else next(iter(services.ENDPOINTS)))
        self.theme = var(value=saved.get('theme', '浅色'))
        self.close_mode = var(value=saved.get('close', 'tray'))
        self.abbr = tk.BooleanVar(value=saved.get('abbr', False))
        self.extra_on = tk.BooleanVar(value=saved.get('extra', False))
        self.extra_scanning = False
        self.extra_count = 0
        self.data_info = var()
        self.purpose = var(value=saved.get('purpose', '文件夹'))
        self.theme_display = var()
        self.purpose_display = var()
        self.api = engine.get_setting('api_profiles', {}) or {}
        self.status = var()
        self.direction = var()
        self.origin = var()
        self.nsource = var()
        self.pronunciation = var()
        self.words = {k: var() for k in ('full', 'initials', 'short')}
        self.style = ttk.Style(root)
        self.style.theme_use('clam')
        root.option_add('*Font', '{Microsoft YaHei UI} 10')
        # Keep the result pane usable when the naming panel is open on a
        # short screen. Only show outer scrollbars when the form cannot fit.
        shell = ttk.Frame(root)
        shell.pack(fill='both', expand=True)
        shell.columnconfigure(0, weight=1); shell.rowconfigure(0, weight=1)
        page = tk.Canvas(shell, highlightthickness=0, bd=0, takefocus=False)
        page.grid(row=0, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(shell, command=page.yview)
        horizontal = ttk.Scrollbar(shell, orient='horizontal', command=page.xview)
        page.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.main = ttk.Frame(page, padding=(20, 14))
        form = page.create_window(0, 0, anchor='nw', window=self.main)
        flows = []
        def fit(event=None):
            width, height = page.winfo_width(), page.winfo_height()
            if width <= 1 or height <= 1:
                return
            available = max(1, width - 40)
            for flow in flows:
                flow(available)
            for label in (self.footer_label, self.status_label, self.pron_label):
                wrap = max(80, available - 40)
                if int(float(label.cget('wraplength') or 0)) != wrap:
                    label.configure(wraplength=wrap)
            need_w, need_h = self.main.winfo_reqwidth(), self.main.winfo_reqheight()
            w, h = max(width, need_w), max(height, need_h)
            page.itemconfigure(form, width=w, height=h)
            page.configure(scrollregion=(0,0,w,h))
            if need_h > height:
                vertical.grid(row=0,column=1,sticky='ns')
            else:
                vertical.grid_remove()
            if need_w > width:
                horizontal.grid(row=1,column=0,sticky='ew')
            else:
                horizontal.grid_remove()
        page.bind('<Configure>', fit)
        self.main.bind('<Configure>', fit)
        self.fit_form = fit
        def wheel(event):
            if not isinstance(event.widget, (tk.Text, ttk.Combobox)) and vertical.winfo_ismapped():
                page.yview_scroll(-1 if event.delta > 0 else 1, 'units')
        root.bind('<MouseWheel>', wheel, add='+')
        self.main.columnconfigure(0, weight=1)
        self.main.rowconfigure(5, weight=1)

        def band(row, kind=ttk.Frame, **kwargs):
            f = kind(self.main, **kwargs)
            f.grid(row=row, column=0, sticky='nsew', pady=4)
            return f
        bar = band(0)
        self.locale_button = ttk.Menubutton(bar, text=i18n.LOCALES[self.locale], takefocus=True, style='Locale.TMenubutton')
        self.locale_menu = tk.Menu(self.locale_button, tearoff=False)
        for code, label in i18n.LOCALES.items():
            self.locale_menu.add_command(label=label, command=lambda c=code: self.switch_locale(c))
        self.locale_button.configure(menu=self.locale_menu)

        self.hotkeys_button = ttk.Button(bar, text='快捷键', command=lambda: self.hotkeys.settings())

        self.brand_labels = []
        if self.ico.is_file():
            try:
                from PIL import Image, ImageTk
                with Image.open(self.ico) as image:
                    self.brand_icon = ImageTk.PhotoImage(image.convert('RGBA').resize((34, 34), Image.Resampling.LANCZOS))
                self.brand_labels.append(left(ttk.Label(bar, image=self.brand_icon), 7))
            except (ImportError, OSError, tk.TclError):
                pass
        self.brand_labels.append(left(ttk.Label(bar, text='译词库', style='Title.TLabel')))

        self.themebox = left(ttk.Button(bar, style='R10.TButton', textvariable=self.theme_display, command=self.toggle_theme))
        left(ttk.Button(bar, text='API 设置', command=self.settings))
        left(self.hotkeys_button)
        self.data_btn = left(ttk.Button(bar, text='数据', command=self.data_dialog))
        left(self.locale_button)
        actions = bar.pack_slaves()
        close_group = ttk.Frame(bar)
        for text, value in [('退出程序', 'exit'), ('最小化到托盘', 'tray')]:
            left(ttk.Radiobutton(close_group, text=text, variable=self.close_mode,
                 value=value, command=self.save_preferences))
        def flow(container, items, right=None):
            # One pack row per line: columns on different lines never constrain
            # one another. Repack only when a real width/locale change needs it.
            rows, previous = [], []
            def arrange(width):
                lines, used = [[]], 0
                for item in items + ([right] if right else []):
                    size = item.winfo_reqwidth() + 4
                    if used and used + size > width:
                        lines.append([]); used = 0
                    lines[-1].append(item); used += size
                if lines == previous: return
                previous[:] = lines
                for item in items + ([right] if right else []): item.pack_forget()
                while len(rows) < len(lines): rows.append(ttk.Frame(container))
                for index, row in enumerate(rows):
                    if index >= len(lines): row.pack_forget(); continue
                    row.pack(fill='x')
                    for item in lines[index]:
                        item.pack(in_=row, side='right' if item == right else 'left', padx=(0,4))
                        item.lift()  # pack -in does not change native stacking order
            flows.append(arrange)
        flow(bar, actions, close_group)
        bar = band(1)
        left(ttk.Label(bar, textvariable=self.direction, style='Heading.TLabel'))
        self.swap_btn = left(ttk.Button(bar, style='R10.TButton', text='⇄ 换向', command=self.swap))
        left(ttk.Label(bar, text='常用外语'))
        self.langbox = left(picker(bar, self.lang, 10, self.pref_changed, style='R10.TCombobox'))
        left(ttk.Label(bar, text='服务'))
        self.providerbox = left(picker(bar, self.provider, 9, self.pref_changed, services.ENDPOINTS, style='R10.TCombobox'))
        left(ttk.Button(bar, text='管理语言', command=self.languages))
        self.check = ttk.Checkbutton(bar, text='缩写建议', variable=self.abbr, command=self.pref_changed)
        flow(bar, bar.pack_slaves(), self.check)
        box = band(2, style='R5.Section.TFrame', padding=(12, 7))
        ttk.Label(box, text='原文', style='Heading.TLabel').pack(anchor='w')
        input_frame = ttk.Frame(box, style='R5.Field.TFrame', padding=5)
        input_frame.pack(fill='x', pady=(3,0))
        self.input = tk.Text(input_frame, height=3, width=1, wrap='word', undo=True, relief='flat', bd=0, highlightthickness=0, padx=3, pady=0)
        self.input.pack(fill='x')
        self.input.bind('<FocusIn>', lambda e: input_frame.state(['focus']))
        self.input.bind('<FocusOut>', lambda e: input_frame.state(['!focus']))
        self.input.bind('<<Modified>>', self.edited)
        bar = band(3)
        options, commands = ttk.Frame(bar), ttk.Frame(bar)

        self.usebox = picker(options, self.purpose_display, 9, self.choice_changed)
        self.usebox.pack(side='left')
        self.go = ttk.Button(commands, style='Accent.TButton', command=self.start)
        self.go.pack(side='right')
        self.force_btn = ttk.Button(commands, text='用当前模型重译', command=lambda: self.start(True))
        self.force_btn.pack(side='right', padx=8)
        self.extra_check = ttk.Checkbutton(commands, text='额外词库', variable=self.extra_on, command=self.pref_changed)
        self.extra_check.pack(side='right')
        flow(bar, [options], commands)
        self.status_label = left(ttk.Label(band(4), textvariable=self.status, style='Hint.TLabel', wraplength=690))
        box = band(5, style='R5.Section.TFrame', padding=(12, 7))
        row = ttk.Frame(box)
        row.pack(fill='x')
        left(ttk.Label(row, text='译文', style='Heading.TLabel'))
        self.source_label = left(ttk.Label(row, textvariable=self.origin, style='Hint.TLabel'))
        self.details_label = left(ttk.Label(row, style='Hint.TLabel'), pad=0)
        self.copybtn = ttk.Button(row, text='复制译文', command=lambda: self.copy(
            self.result['text']) if self.result else None)
        self.copybtn.pack(side='right')
        box = ttk.Frame(box, style='R5.Field.TFrame', padding=5)
        box.pack(fill='both', expand=True, pady=(4,0))
        self.pron_label = ttk.Label(box, textvariable=self.pronunciation, style='Reading.TLabel', wraplength=710)
        self.output = tk.Text(box, height=3, width=1, wrap='word', relief='flat',
                              bd=0, highlightthickness=0, padx=4, pady=0, state='disabled')
        self.result_scroll = ttk.Scrollbar(box, orient='vertical', command=self.output.yview)
        self.output.configure(yscrollcommand=self.result_scrolled, tabstyle='wordprocessor')
        self.output.bind('<Configure>', lambda e: self.output.configure(
            tabs=(max(48, e.width//3), max(96, e.width//2))))
        self.output.pack(fill='both', expand=True)
        self.names = band(6, ttk.LabelFrame, text=' 英文命名与缩写 ', padding=8)
        self.names.columnconfigure(1, weight=1)
        name_header = ttk.Frame(self.names)
        name_header.grid(row=0, columnspan=3, sticky='w')
        self.name_context = left(ttk.Label(name_header, style='Hint.TLabel'), 0)
        self.name_origin = left(ttk.Label(name_header, textvariable=self.nsource, style='Hint.TLabel'), 0)
        self.name_provider = left(ttk.Label(name_header, style='Hint.TLabel'), 0)
        for i, (k, label) in enumerate(zip(self.words, ('完整名称', '首字母缩写', '易读短名')), 1):
            ttk.Label(self.names, text=label).grid(row=i, column=0, sticky='w', padx=4)
            ttk.Entry(self.names, textvariable=self.words[k], state='readonly', style='R5.TEntry').grid(
                row=i, column=1, sticky='ew', padx=6)
            ttk.Button(self.names, text='复制', command=lambda key=k: self.copy(
                self.words[key].get())).grid(row=i, column=2, pady=2)
            self.names.rowconfigure(i, uniform='nameRows', weight=1)
        footer = band(7)
        self.footer_label = ttk.Label(footer, text='本地优先 · 仅缓存未命中或显式重译时请求服务。不会修改或重命名文件。',
                  style='Hint.TLabel')
        self.footer_label.pack(anchor='w')
        self.credit = var()
        if sys.platform == 'win32':
            from credit_tip import CreditTip
            self.credit_tip = CreditTip(root, self.brand_labels, self.credit, self.theme)
        self.static = self.static_widgets(self.main)
        self.render_static(self.static)
        self.apply_theme()
        self.refresh()
        root.bind('<Map>', lambda e: apply_caption(root, self.theme.get() == '深色') if e.widget == root else None, add='+')
        root.bind('<FocusOut>', self.clear_text_range, add='+')
        root.protocol('WM_DELETE_WINDOW', self.close)
        from editor_feedback import EditorFeedback
        wait_slot = ttk.Frame(options, width=102, height=14)
        wait_slot.pack(side='left', padx=4)
        self.editor_feedback = EditorFeedback(self.input, self.go, self.force_btn, lambda: self.locale, slot=wait_slot)
        root.after(35, self.poll)
        from hotkeys import Hotkeys
        self.hotkeys = Hotkeys(self)
        root.after_idle(self.watch_extra)

    def t(self, key):
        return i18n.text(self.locale, key)

    def static_widgets(self, parent):
        bindings = []
        for w in parent.winfo_children():
            if 'text' in w.keys() and not ('textvariable' in w.keys() and str(w['textvariable'])):
                key = str(w['text']).strip()
                if w != self.locale_button and key in i18n.STRINGS:
                    bindings.append((w, key))
            bindings.extend(self.static_widgets(w))
        return bindings

    def render_static(self, bindings):
        for widget, key in bindings:
            widget.configure(text=self.t(key))

    def code(self):
        return next((k for k, v in LANG.items() if self.t(v) == self.lang.get()), '')

    def set_status(self, key):
        self.status_key = key
        self.status.set(self.t(key))

    def toggle_theme(self):
        self.theme.set('浅色' if self.theme.get() == '深色' else '深色')
        self.theme_display.set(self.t(self.theme.get()))
        self.apply_theme()
        self.save_preferences()

    def choice_changed(self):
        self.purpose.set(next(k for k in USES if self.t(k) == self.purpose_display.get()))
        self.pref_changed()

    def switch_locale(self, locale):
        if locale not in i18n.LOCALES or self.locale == locale:
            return
        code = self.code()
        self.locale = locale
        self.lang.set(self.t(LANG.get(code, '')))
        self.root.title(self.t('译词库（TKS）'))
        self.locale_button.configure(text=i18n.LOCALES[locale])
        self.render_static(self.static)
        self.render_controls()
        self.render_result_labels()
        if not self.result:
            self.show_text(self.t('等待翻译'))
        self.set_status(self.status_key)
        if self.busy:
            self.lock_settings(True)
        if self.tray:
            self.tray.title = self.root.title()
            self.tray.update_menu()
        # Independent atomic preference: switching while a worker holds the
        # translation database lock must not block Tk or mutate cache rows.
        temp = None
        try:
            path = self.engine.data_dir/'ui-language'
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
                temp = f.name
                f.write(locale.encode('ascii'))
            os.replace(temp, path)
        except OSError:
            self.set_status('界面语言未能保存。')
        finally:
            if temp:
                Path(temp).unlink(missing_ok=True)

    def save_preferences(self):
        self.engine.set_setting('ui', dict(favorites=self.favorites, language=self.code(), reverse=self.reverse, provider=self.provider.get(
        ), theme=self.theme.get(), close=self.close_mode.get(), extra=self.extra_on.get(), abbr=self.abbr.get(), purpose=self.purpose.get()))

    def round_buttons(self, dark, bg, fg, field, hover, accent):
        """Keep ttk's native bindings and indicator; nine-slice the button surface."""
        from PIL import Image, ImageDraw, ImageTk
        st = self.style
        if not hasattr(self, '_button_images'):
            self._button_images = {}
        scale = self.root.winfo_fpixels('1i') / 96
        px = lambda n: max(1, round(n * scale))
        r, inset = px(10), px(3)
        side = 2 * (r + inset) + 3
        edge = '#78879b' if dark else '#9baabd'
        focus = '#9accff' if dark else '#154e9a'
        def surface(name, role):
            element = 'Round' + name + ('Dark' if dark else 'Light')
            if element in self._button_images:
                return element
            # ttk tiles the center patch. A 3px tile is fine on a button,
            # but would require thousands of native blits on a large panel.
            size = side + 125 if role in ('Section','Field') else side
            def image(state):
                # Supersample at 4x for smooth curves at any Windows scale.
                s = size*4
                im = Image.new('RGBA', (s,s)); draw = ImageDraw.Draw(im)
                def shape(pad, radius, fill, outline=None):
                    p = pad*4
                    draw.rounded_rectangle((p,p,s-1-p,s-1-p), radius=radius*4,
                                           fill=fill, outline=outline, width=px(1)*4)
                if role in ('Field','Section','Picker','Value'):
                    fill = bg if role == 'Section' else field
                    if role == 'Picker' and ('hover' in state or 'pressed' in state):
                        fill = hover
                    shape(0, px(5), fill, focus if 'focus' in state else edge)
                elif role == 'control':
                    fill = bg if state == 'disabled' else edge if 'pressed' in state else hover if 'hover' in state else field
                    shape(0, r, fill, focus if 'focus' in state else edge)
                elif role == 'choice':
                    if 'hover' in state or 'pressed' in state:
                        shape(0, px(5), hover)
                else:
                    fill = accent if role=='accent' else field
                    if 'disabled' in state: fill = bg
                    shape(0, r, fill, focus if 'focus' in state else edge)
                    if 'hover' in state or 'pressed' in state:
                        hi = ('#235487' if 'pressed' in state else '#397cb5') if role=='accent' else (edge if 'pressed' in state else hover)
                        shape(inset, px(5), hi)
                return ImageTk.PhotoImage(im.resize((size,size), Image.Resampling.LANCZOS), master=self.root)
            states = [('disabled','disabled'),('pressed focus','pressed-focus'),('pressed','pressed'),
                      ('active focus','hover-focus'),('active','hover'),('focus','focus')]
            if role == 'control' and name == 'control':
                states[3:3] = [('user1 focus','hover-focus'),('user1','hover')]
            default = image('normal')
            variants = [(spec.split(),image(tag)) for spec,tag in states]
            self._button_images[element] = [default]+[im for _,im in variants]
            st.element_create(element, 'image', default, *(tuple(spec)+(im,) for spec,im in variants),
                              border=r+inset, padding=0, sticky='nsew')
            return element
        for style, name, role in [('TButton','Button','normal'), ('Accent.TButton','Accent','accent'),
                                  ('R10.TButton','ControlButton','control'), ('Locale.TMenubutton','Locale','normal')]:
            label = 'Menubutton.label' if 'Menubutton' in style else 'Button.label'
            content = [('Button.padding', {'sticky':'nsew', 'children':[(label, {'sticky':'nswe'})]})]
            st.layout(style, [(surface(name, role), {'sticky':'nsew','children':content})])
            st.configure(style, padding=(px(9),px(4)), width=0, anchor='center')
            # The transparent R10 corners must reveal the surrounding frame in every state.
            st.configure(style, background=bg)
            st.map(style, background=[('disabled',bg),('!disabled',bg)],
                   foreground=[('disabled', '#98a2af' if dark else '#677486'),
                                       ('!disabled','white' if role=='accent' else fg)])
        # Nine-sliced frames keep the same corner radius when resized.
        for style, role, child in [('R5.Field.TFrame','Field',None), ('R5.Section.TFrame','Section',None),
                                   ('R10.TCombobox','control','Combobox.textarea'), ('R5.TCombobox','Picker','Combobox.textarea'), ('R5.TEntry','Value','Entry.textarea')]:
            elem = surface(role, role)
            contents = [(child, {'sticky':'nsew'})] if child else []
            opts = {'sticky':'nsew'}
            if child:
                opts['children'] = [('padding', {'sticky':'nsew', 'children':contents})]
            st.layout(style, [(elem, opts)])
            if child:
                st.configure(style, padding=(px(8), px(4)), foreground=fg, fieldbackground=field)
                if role == 'control':
                    st.map(style, fieldbackground=[('disabled',bg),('user1',hover),('readonly',field)])
        for style, prefix in [('TRadiobutton','Radiobutton'), ('TCheckbutton','Checkbutton')]:
            native = st.layout(style) if not hasattr(self, '_choice_layouts') or style not in self._choice_layouts else self._choice_layouts[style]
            if not hasattr(self, '_choice_layouts'): self._choice_layouts = {}
            self._choice_layouts[style] = native
            st.layout(style, [(surface(prefix,'choice'), {'sticky':'nsew','children':native})])
            st.map(style, background=[('active',bg)])

    def apply_theme(self):
        dark = self.theme.get() == '深色'
        bg, fg, field, muted, accent, hover = ('#202631', '#f1f5fa', '#303947', '#afbece', '#32679a', '#425264') if dark else (
            '#f4f6fa', '#203145', '#ffffff', '#546578', '#2865a4', '#d7e4f1')
        st = self.style
        st.configure('.', background=bg, foreground=fg,
                     fieldbackground=field, font=('Microsoft YaHei UI', 10))
        st.configure('Title.TLabel', font=('Microsoft YaHei UI', 19, 'bold'))
        st.configure('Heading.TLabel', font=('Microsoft YaHei UI', 11, 'bold'))
        st.configure('Hint.TLabel', foreground=muted)
        st.configure('Local.Hint.TLabel', foreground='#82dba0' if dark else '#216636')
        st.configure('Extra.Hint.TLabel', foreground='#ffae67' if dark else '#964600')
        st.configure('Api.Hint.TLabel', foreground='#ff8585' if dark else '#ac2330')
        if hasattr(self, 'editor_feedback'):
            self.editor_feedback.bar.configure(background=bg)
        # Button and choice state palettes are installed by round_buttons.
        st.map('TCombobox', fieldbackground=[('readonly', field)], foreground=[('readonly', fg)])
        st.map('TEntry', fieldbackground=[('readonly', field)])
        self.input.configure(highlightbackground='#78879b' if dark else '#9baabd',
                             highlightcolor='#9accff' if dark else '#154e9a')
        st.configure('Reading.TLabel', foreground='#94caff' if dark else '#1964a5', background=field)
        self.round_buttons(dark, bg, fg, field, hover, accent)
        apply_caption(self.root, dark)
        self.output.tag_configure('primary', font=('Microsoft YaHei UI', 17, 'bold'))
        self.output.tag_configure('heading', font=('Microsoft YaHei UI', 10, 'bold'), spacing1=9)
        self.output.tag_configure('pos', background=hover, foreground=fg)
        self.output.tag_configure('gloss', foreground=muted)
        self.output.tag_configure('alternative', spacing1=4)
        self.root.configure(bg=bg)
        for opt, color in [('background', field), ('foreground', fg), ('selectBackground', accent), ('selectForeground', 'white')]:
            self.root.option_add('*TCombobox*Listbox.'+opt, color)
        for w in (self.input, self.output):
            w.configure(bg=field, fg=fg, insertbackground=fg, selectbackground=accent)

    def pref_changed(self): self.apply_theme(); self.refresh(); self.save_preferences()

    def context(self): return (self.input.get('1.0', 'end-1c'), self.code(),
                               self.reverse, self.provider.get(), self.purpose.get(), self.abbr.get())

    def edited(self, event):
        if self.input.edit_modified():
            self.input.edit_modified(False)
            self.refresh()
            if self.busy:
                self.lock_settings(True)

    def show_text(self, text):
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.insert('1.0', text)
        self.output.configure(state='disabled')

    def result_scrolled(self, first, last):
        self.result_scroll.set(first, last)
        if float(first) > 0 or float(last) < 1:
            self.result_scroll.pack(side='right', fill='y', before=self.output)
        else:
            self.result_scroll.pack_forget()

    def render_translation(self, tr):
        view = self.output
        view.configure(state='normal')
        view.delete('1.0', 'end')
        view.insert('end', tr['text'], 'primary')

        def metadata(item, separator):
            pos = i18n.POS.get(item.get('pos'), {}).get(self.locale)
            if pos and item.get('kind', tr.get('kind')) != 'sentence':
                view.insert('end', separator); view.insert('end', ' '+pos+' ', 'pos')
                separator = '\t' if separator == '\t' else '  '
            elif separator == '\t':
                separator = '\t\t'
            glosses = item.get('gloss')
            if glosses or (pos and tr.get('dictionary') != 'Kaikki' and item.get('kind', tr.get('kind')) != 'sentence'):
                gloss = glosses.get(self.locale) if isinstance(glosses, dict) else None
                if not gloss:
                    gloss = self.t('暂无此语言的释义，可用当前模型重译。')
                view.insert('end', separator + gloss, 'gloss')

        metadata(tr, '\n')
        seen = {tr['text']}
        for item in tr.get('alternatives') or ():
            word = item.get('text') if isinstance(item, dict) else None
            if not word or word in seen:
                continue
            if len(seen) == 1:
                view.insert('end', '\n' + self.t('其他翻译'), 'heading')
            seen.add(word)
            view.insert('end', '\n'+word, 'alternative')
            metadata(item, '\t')
        view.configure(state='disabled')
        view.yview_moveto(0)

    def render_controls(self):
        self.credit.set(self.t('作者：神乐聪') + '  ·  ' + self.t('版本') + ' ' + VERSION)
        self.theme_display.set(self.t(self.theme.get()))
        self.usebox.configure(values=[self.t(s) for s in USES])
        self.purpose_display.set(self.t(self.purpose.get()))
        code = self.code()
        english = code == 'en' and not self.reverse
        if not english:
            self.abbr.set(False)
        self.langbox.configure(values=[self.t(LANG[c]) for c in self.favorites],
                               state='readonly' if code else 'disabled')
        self.check.configure(state='normal' if english else 'disabled')
        self.extra_check.configure(state='normal' if self.extra_available() and not self.busy else 'disabled')
        self.swap_btn.configure(state='normal' if code else 'disabled')
        lang, zh = self.t(LANG.get(code, '')), self.t('中文')
        self.direction.set((f'{lang} → {zh}' if self.reverse else f'{zh} → {lang}') if code else self.t('未选择外语'))
        naming = english and self.abbr.get()
        if naming:
            self.names.grid()
            self.usebox.pack(side='left')
        else:
            self.names.grid_remove()
            self.usebox.pack_forget()
        for w in (self.go, self.force_btn):
            w.configure(state='normal' if code and not self.busy else 'disabled')
        self.go.configure(text=self.t('翻译并获取建议' if naming else '翻译'))
        self.root.after_idle(self.fit_form)

    def refresh(self):
        self.render_controls()
        code = self.code()
        english = code == 'en' and not self.reverse
        self.result = None
        self.retained_result = False
        self.show_text(self.t('等待翻译'))
        self.copybtn.configure(state='disabled')
        self.name_result = None
        self.render_result_labels()
        [v.set('') for v in self.words.values()]
        self.set_status(
            '正在处理…' if self.busy else '请先添加一种外语。' if not code else '仅译入英语时可使用缩写建议。' if not english else '就绪')

    def swap(self):
        if not self.code():
            return
        text = self.result['text'] if self.result else ''
        self.reverse = not self.reverse
        self.input.delete('1.0', 'end')
        self.input.insert('1.0', text)
        self.pref_changed()

    def copy(self, text):
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.set_status('已复制。')

    def change_favorites(self, codes):
        active = self.code()
        self.favorites = list(dict.fromkeys(c for c in codes if c in LANG))
        active = active if active in self.favorites else next(iter(self.favorites), '')
        self.lang.set(self.t(LANG.get(active, '')))
        self.pref_changed()

    @staticmethod
    def clear_text_range(event):
        w = event.widget
        if isinstance(w, tk.Text):
            w.tag_remove('sel', '1.0', 'end')
        elif isinstance(w, (tk.Entry, ttk.Entry)):
            w.selection_clear()

    def popup(self, title):
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.lift()
            return None
        d = self.dialog = tk.Toplevel(self.root)
        d.attributes('-alpha', 0)
        d.title(self.t(title))
        d.transient(self.root)
        d.bind('<FocusOut>', self.clear_text_range, add='+')
        d.bind('<Map>', lambda e: apply_caption(d, self.theme.get() == '深色') if e.widget == d else None, add='+')
        d.resizable(False, False)
        d.grab_set()
        d.bind('<Escape>', lambda e: d.destroy())
        return d

    def show_settings_dialog(self, dialog):
        dialog.update_idletasks()
        self.hotkeys.center_settings(dialog)
        dialog.attributes('-alpha', 1)

    def extra_available(self):
        direction = (self.code(),'zh') if self.reverse else ('zh',self.code())
        return not self.extra_scanning and direction in self.engine.extra.directions

    def scan_extra(self, force=False):
        if self.extra_scanning:
            return
        self.extra_scanning = True
        self.extra_count = 0
        self.extra_check.state(['disabled'])
        def scan():
            count = self.engine.extra.refresh(force)
            self.events.put(('extra', count))
        threading.Thread(target=scan, daemon=True, name='CEDICT-validation').start()

    def watch_extra(self):
        extra = self.engine.extra
        if extra.signature() != extra.snapshot[0] or self.extra_count != extra.snapshot[1]:
            self.scan_extra()
        if not self.exiting:
            self.root.after(1000, self.watch_extra)

    def describe_data(self):
        data = self.engine.data_dir
        rows = []
        for kind, folder, label in [('local', data, '本地词库'), ('plugin', self.engine.extra.plugin, '额外词库')]:
            try:
                size = sum((folder/p).stat().st_size for p in data_locations.files(folder, kind))
                volume = f'{size / 1048576:.2f} M'
            except OSError:
                volume = '—'
            rows.append(f'{self.t(label)} · {volume}\n{folder}')
        dictionaries = []
        for (src,dst),count in self.engine.extra.directions.items():
            name = 'CC-CEDICT' if src=='zh' else 'Kaikki'
            language = lambda code: self.t('中文' if code=='zh' else LANG[code])
            dictionaries.append(f'{name} · {language(src)} → {language(dst)} · {count:,}')
        dictionary = '\n'.join(dictionaries) or self.t('无有效词库')
        self.data_info.set('\n\n'.join(rows + [dictionary]))

    def move_data(self, kind):
        if self.busy or self.extra_scanning:
            messagebox.showinfo(self.t('数据'), self.t('请等待当前任务完成。'), parent=self.dialog)
            return
        folder = filedialog.askdirectory(parent=self.dialog, mustexist=True)
        if not folder:
            return
        folder = Path(folder)
        dest = folder / ('TKS-Data' if kind == 'local' else 'Plugin')
        src = self.engine.data_dir if kind == 'local' else self.engine.extra.plugin
        if not messagebox.askokcancel(self.t('数据'), f'{src}\n→ {dest}\n\n' + self.t('校验成功后删除旧文件。'), parent=self.dialog):
            return
        try:
            with self.instance.exclusive():
                remaining = data_locations.relocate(self.engine.root, kind, folder)
                self.engine = Engine(self.engine.root)
                if self.monitor:
                    self.monitor.path = self.engine.data_dir/'monitor'/self.monitor.path.name
            self.scan_extra(True)
            self.describe_data()
            if remaining:
                messagebox.showwarning(self.t('数据'), self.t('以下旧文件未能清理。') + '\n' + '\n'.join(remaining), parent=self.dialog)
        except Exception as exc:
            messagebox.showerror(self.t('数据'), str(exc), parent=self.dialog)

    def data_dialog(self):
        dialog = self.popup('数据')
        if dialog is None: return
        box = ttk.Frame(dialog, padding=14); box.pack(fill='both')
        ttk.Label(box, textvariable=self.data_info, wraplength=510, justify='left').pack(anchor='w')
        actions = ttk.Frame(box)
        actions.pack(anchor='w', pady=(10, 0))
        for kind, label in [('local', '迁移本地词库'), ('plugin', '迁移额外词库')]:
            left(ttk.Button(actions, text=self.t(label), command=lambda k=kind: self.move_data(k)))
        self.data_refresh = ttk.Button(box, text=self.t('刷新'), command=lambda:self.scan_extra(True))
        self.data_refresh.pack(anchor='e', pady=5)
        self.describe_data()
        self.show_settings_dialog(dialog)

    def languages(self):
        d = self.popup('管理常用语言')
        if not d:
            return
        frame = ttk.Frame(d, padding=16)
        frame.pack()
        ttk.Label(frame, text='选择显示在常用外语栏的语言').grid(row=0, columnspan=3, pady=6)
        variables = {}
        for i, (code, name) in enumerate(LANG.items()):
            variables[code] = tk.BooleanVar(value=code in self.favorites)
            ttk.Checkbutton(frame, text=name, variable=variables[code]).grid(
                row=i//3+1, column=i % 3, sticky='w', padx=7, pady=5)

        def save():
            chosen = [k for k, v in variables.items() if v.get()]
            added = [k for k in chosen if k not in self.favorites]
            if added:
                self.lang.set(self.t(LANG[added[-1]]))
            self.change_favorites(chosen)
            d.destroy()
        ttk.Button(frame, text='应用', command=save).grid(row=5, column=2, pady=6)
        self.render_static(self.static_widgets(frame))
        self.show_settings_dialog(d)

    def stored_key(self, provider):
        if provider in self.keys:
            return self.keys[provider]
        blob = self.api.get(provider, {}).get('protected')
        return services.unprotect(blob) if blob else ''

    def store_profile(self, provider, model, key, remember):
        item = {'model': model.strip()}
        if remember and key:
            item['protected'] = services.protect(key)
        updated = dict(self.api)
        updated[provider] = item
        self.engine.set_setting('api_profiles', updated)
        self.api = updated
        self.keys[provider] = key
        self.provider.set(provider)
        self.pref_changed()

    def settings(self):
        d = self.popup('API 设置')
        if not d:
            return
        frame = ttk.Frame(d, padding=18)
        frame.pack(fill='both')
        pv = tk.StringVar(value=self.provider.get())
        endpoint = tk.StringVar()
        model = tk.StringVar()
        key = tk.StringVar()
        remember = tk.BooleanVar()
        note = tk.StringVar()

        def fill():
            name = pv.get()
            cfg = self.api.get(name, {})
            endpoint.set(services.ENDPOINTS[name])
            model.set(cfg.get('model', ''))
            remember.set(bool(cfg.get('protected')))
            note.set(self.t('仅当前进程保存密钥；勾选后用 Windows DPAPI 加密保存。'))
            try:
                key.set(self.stored_key(name))
            except Exception:
                key.set('')
                remember.set(False)
                note.set(self.t('无法解密已存密钥。请重新输入后应用。'))
        widgets = (combo(frame, pv, services.ENDPOINTS, 34, fill), ttk.Entry(frame, textvariable=endpoint, width=50,
                   state='readonly'), ttk.Entry(frame, textvariable=model), ttk.Entry(frame, textvariable=key, show='•'))
        for i, (label, w) in enumerate(zip(('服务商', '接口基础地址（预设）', '模型 ID', 'API Key（密钥）'), widgets)):
            ttk.Label(frame, text=label).grid(row=i, column=0, sticky='w', pady=6, padx=(0, 10))
            w.grid(row=i, column=1, sticky='ew')
        ttk.Checkbutton(frame, text='记住此服务商的密钥（仅当前 Windows 用户）', variable=remember).grid(
            row=4, columnspan=2, sticky='w', pady=5)
        ttk.Label(frame, textvariable=note, style='Hint.TLabel').grid(row=5, columnspan=2, sticky='w')

        def save():
            try:
                self.store_profile(pv.get(), model.get(), key.get().strip(), remember.get())
            except Exception:
                note.set(self.t('设置未能保存，请检查软件目录权限或系统加密服务。'))
                return
            d.destroy()
            self.set_status('设置已应用，未请求 API。')
        ttk.Button(frame, text='应用设置', command=save).grid(row=6, column=1, sticky='e', pady=8)
        self.render_static(self.static_widgets(frame))
        fill()
        self.show_settings_dialog(d)

    def lock_settings(self, locked):
        # Some engine implementations hold a SQLite write lock during a
        # request. Don't let preference writes on the Tk thread wait on it.
        def walk(w):
            for child in w.winfo_children():
                if isinstance(child, (ttk.Button, ttk.Combobox, ttk.Checkbutton, ttk.Radiobutton)):
                    child.state(['disabled' if locked else '!disabled'])
                walk(child)
        for band in self.main.winfo_children():
            if int(band.grid_info().get('row', 99)) <= 3:
                walk(band)

    def start(self, force=False):
        clicked = perf_counter() if self.monitor else None
        if self.busy or (self.dialog and self.dialog.winfo_exists()):
            return
        ctx = self.context()
        text, code, rev, provider, purpose, abbr = ctx
        if not code or not text.strip():
            self.set_status('请先输入原文并选择外语。')
            return
        old = self.result if getattr(self, 'rendered_ctx', None) == ctx else None
        operation = self.monitor.begin(clicked) if self.monitor else None
        src, dst = (code, 'zh') if rev else ('zh', code)
        use_extra = self.extra_on.get() and not self.extra_check.instate(['disabled'])
        cfg = dict(self.api.get(provider, {}))
        model = cfg.get('model', '')
        key = self.keys.get(provider)
        old_names = self.name_result if old else None
        self.busy = True
        self.editor_feedback.start()
        if old:
            self.render_controls()
        else:
            self.refresh()
        self.lock_settings(True)
        self.set_status('正在检查记录并处理请求…')

        def work():
            translation = names = None
            error = ''
            client = None

            def call(prompt):
                nonlocal client
                if client is None:
                    try:
                        secret = key if key is not None else services.unprotect(
                            cfg['protected']) if cfg.get('protected') else ''
                        client = services.client(provider, model, secret)
                    except (ValueError, OSError) as exc:
                        raise APIUnavailable from exc
                try:
                    return client(prompt)
                except (RuntimeError, OSError) as exc:
                    # HTTP rejection or transport failure, not SQLite or invalid JSON.
                    raise APIUnavailable from exc
            try:
                def stage(name, fn, *args, **kwargs):
                    return operation.run(name, fn, *args, **kwargs) if operation else fn(*args, **kwargs)
                translation = stage('translation', self.engine.translate, text, src, dst, provider, model, call, force=force, **({'extra':True} if use_extra else {}))
                if dst == 'en' and abbr and translation['source'] not in ('composed', 'external_local'):
                    names = stage('abbreviations', self.engine.suggest, text, src, dst, translation,
                                                USES[purpose], provider, model, call)
            except Exception as exc:
                if isinstance(exc, APIUnavailable) and not translation and not force:
                    error = '请检查API是否可用。'
                else:
                    error = '命名建议未取得，译文已保留。' if translation else '未取得新译文，原有记录不变。'
                    error += ' 请检查模型 ID、密钥、网络和目录权限。'
            self.events.put(('done', (ctx, translation or old, names if translation else old_names, error, operation, translation is None and old is not None)))
        threading.Thread(target=work, daemon=True, name='TKS-request').start()

    def finish(self, ctx, tr, names, error, operation=None, retained=False):
        self.editor_feedback.stop()
        self.busy = False
        self.lock_settings(False)
        unchanged = ctx == self.context()
        self.refresh()
        if not unchanged:
            self.set_status('先前请求已结束；当前输入尚未翻译。')
            if operation:
                self.root.update_idletasks()
                operation.rendered('stale')
            return
        if tr:
            self.rendered_ctx = ctx
            self.result = tr
            self.retained_result = retained
            self.copybtn.configure(state='normal')
            if not error:
                self.set_status('译文已就绪。')
        self.name_result = names
        if names:
            for k, v in self.words.items():
                v.set(names[k])
        self.render_result_labels()
        if error:
            self.set_status(error)
        if operation:
            self.root.update_idletasks()
            status = ('partial' if operation.row['abbreviations'] else 'failed') if error else 'ok'
            operation.rendered(status)

    def render_result_labels(self):
        tr, names = self.result, self.name_result
        self.origin.set(self.t('尚无结果'))
        self.source_label.configure(style='Hint.TLabel')
        self.details_label.configure(text='')
        self.name_context.configure(text=self.t('按所选用途提供完整名称、缩写和短名。'))
        self.nsource.set('')
        self.name_provider.configure(text='')
        reading = ''
        if tr:
            self.render_translation(tr)
            kind = {'term': '词汇', 'word': '词汇', 'sentence': '句子'}.get(tr['kind'], tr['kind'])
            source = tr['source']
            self.origin.set(self.t('保留的译文' if self.retained_result else
                                   'API 翻译' if source == 'api' else '额外词库' if source == 'external_local' else SOURCES.get(source, source)))
            self.source_label.configure(style=source_style(source, self.retained_result))
            self.details_label.configure(text=' · '.join(filter(None, [self.t(kind), tr.get('dictionary'), tr.get('provider'), tr.get('model')])))
            dst = 'zh' if self.reverse else self.code()
            label = {'en':'英语音标（IPA）', 'ja':'日语罗马音（赫本式）', 'zh':'中文拼音（带声调）'}.get(dst)
            value = tr.get('pronunciation')
            if label and isinstance(value, str) and value.strip():
                reading = self.t(label) + ': ' + value.strip()
        self.pronunciation.set(reading)
        if reading:
            self.pron_label.pack(before=self.output, fill='x', padx=6)
        else:
            self.pron_label.pack_forget()
        if names:
            hint = {'文件夹':'文件夹名 · 无扩展名', '文件':'文件名主体 · 保留扩展名', '人物':'人物名 · 按意象创作'}[self.purpose.get()]
            source = names['source']
            self.name_context.configure(text=f'{self.t(hint)}  |  ')
            self.nsource.set(self.t('额外词库' if source == 'external_local' else SOURCES.get(source, source)))
            self.name_origin.configure(style=source_style(source, self.retained_result))
            self.name_provider.configure(text=f" · {names['provider']}" if names.get('provider') else '')


    def poll(self):
        while not self.events.empty() and not self.exiting:
            op, val = self.events.get_nowait()
            if op == 'done':
                self.finish(*val)
            elif op == 'extra':
                self.extra_scanning = False
                self.extra_count = val
                self.extra_check.configure(state='normal' if self.extra_available() and not self.busy else 'disabled')
                if hasattr(self, 'data_refresh') and self.data_refresh.winfo_exists(): self.describe_data()
            elif op == 'show':
                self.restore()
            elif op == 'quit':
                self.exit()
            elif op == 'tray-ready':
                if self.tray_available():
                    self.root.withdraw()
                else:
                    self.set_status('托盘图标不可用；窗口保持打开。')
            elif op == 'tray-error':
                self.restore()
                self.tray = None
                self.set_status('托盘图标不可用；窗口保持打开。')
        if not self.exiting:
            if sys.platform == 'win32':
                self.credit_tip.poll()
            self.root.after(35, self.poll)

    def tray_available(self):
        # pystray.visible alone does not verify Explorer accepted NIM_ADD.
        icon = self.tray
        if not icon or not icon.visible or not getattr(icon, '_hwnd', None):
            return False

        class Identifier(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND),
                        ('uID', wintypes.UINT), ('guidItem', ctypes.c_byte*16)]
        # 0.19.5 passes hID rather than uID to NOTIFYICONDATAW, leaving
        # the native uID at zero. Both candidates use our own tray HWND.

        def registered(uid):
            nid = Identifier(ctypes.sizeof(Identifier), icon._hwnd, uid)
            rect = wintypes.RECT()
            return ctypes.windll.shell32.Shell_NotifyIconGetRect(ctypes.byref(nid), ctypes.byref(rect)) == 0
        try:
            return registered(0) or registered(id(icon) & 0xffffffff)
        except (AttributeError, OSError):
            return False

    def close(self):
        if self.close_mode.get() == 'tray':
            self.hide_to_tray()
        else:
            self.exit()

    def hide_to_tray(self):
        if self.tray:
            if self.tray_available():
                self.root.withdraw()
            else:
                self.set_status('托盘尚未就绪；窗口保持打开。')
            return
        try:
            import pystray
            from PIL import Image
            with Image.open(self.ico) as img:
                image = img.convert('RGBA')
            menu = pystray.Menu(pystray.MenuItem(lambda item: self.t('显示译词库'), lambda: self.events.put(
                ('show', None)), default=True), pystray.MenuItem(lambda item: self.t('退出程序'), lambda: self.events.put(('quit', None))))
            icon = self.tray = pystray.Icon('TKS', image, self.root.title(), menu)
        except Exception:
            self.set_status('托盘图标不可用；窗口保持打开。可选择「退出程序」。')
            return

        def setup(i):
            try:
                i.visible = True
                self.events.put(('tray-ready', None))
            except Exception:
                self.events.put(('tray-error', None))
                i.stop()

        def loop():
            try:
                icon.run(setup)
            except Exception:
                self.events.put(('tray-error', None))
        threading.Thread(target=loop, daemon=True, name='TKS-tray').start()

    def restore(self): self.root.deiconify(); self.root.lift()

    def exit(self):
        if self.exiting:
            return
        self.exiting = True
        if self.monitor:
            self.monitor.close('exit')
        self.hotkeys.close()
        if self.tray:
            self.tray.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        instance = data_locations.Instance(APP_DIR)
        app = App(root, Engine(APP_DIR))
        app.instance = instance
    except Exception:
        locale = read_locale(APP_DIR/'data')
        messagebox.showerror(i18n.text(locale, '译词库'), i18n.text(locale, '启动失败。请从可写目录运行，并检查 data 数据库和依赖。'), parent=root)
        root.destroy()
        return 1
    # A withdrawn canvas still measures 1x1. Map invisibly so Configure,
    # geometry managers and Tk's idle redraws can finish before the reveal.
    root.attributes('-alpha', 0.0)
    def reveal():
        root.update_idletasks()
        root.attributes('-alpha', 1.0)

    def first_map(event):
        if event.widget is root:
            root.unbind('<Map>', binding)
            root.after_idle(reveal)

    binding = root.bind('<Map>', first_map, add='+')
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
