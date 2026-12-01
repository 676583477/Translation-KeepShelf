"""Editor-scoped keyboard commands, wait indicator and action hints."""
import ctypes as C
import sys
import tkinter as tk
from tkinter import ttk


def ime_active(w):
    if sys.platform != 'win32':
        return False
    a = C.windll.imm32
    hwnd = C.c_void_p(w.winfo_id())
    a.ImmGetContext.restype = C.c_void_p
    ctx = C.c_void_p(a.ImmGetContext(hwnd))
    if not ctx.value:
        return False
    try:
        return a.ImmGetCompositionStringW(ctx, 8, None, 0) > 0
    finally:
        a.ImmReleaseContext(hwnd, ctx)


HINTS = {'zh': ('Enter：翻译；Shift+Enter：换行', 'Alt+Enter：用当前模型重译，可能消耗 Token'),
         'en': ('Enter: translate; Shift+Enter: new line', 'Alt+Enter: retranslate with current model (may use tokens)'),
         'ja': ('Enter：翻訳、Shift+Enter：改行', 'Alt+Enter：現在のモデルで再翻訳（トークンを消費する場合があります）')}


class EditorFeedback:
    def __init__(self, editor, go, force, locale, composing=ime_active, slot=None):
        self.editor, self.locale = editor, locale
        self.tip = self.timer = self.tick = None
        self.bar = tk.Canvas(slot, width=98, height=6, bd=0, highlightthickness=0,
                             background=ttk.Style(slot).lookup('TFrame', 'background')) if slot is not None else None
        def key(e, button):
            if composing(editor):
                return 'break'
            if button is None:
                return None  # normal Text class binding for a newline
            if not button.instate(['disabled']):
                button.invoke()
            return 'break'
        for seq, button in (('<Return>',go),('<Alt-Return>',force),('<Shift-Return>',None)):
            editor.bind(seq, lambda e,b=button:key(e,b))
        for seq in ('<Control-Return>','<Control-Alt-Return>','<Alt-Shift-Return>'):
            editor.bind(seq, lambda e:'break')
        for i,w in enumerate((go,force)):
            w.bind('<Enter>',lambda e,w=w,i=i:self.queue_hint(w,i),add='+')
            for seq in ('<Leave>','<ButtonPress>','<Unmap>'):
                w.bind(seq,lambda e:self.hide_hint(),add='+')
    def queue_hint(self,w,i):
        self.hide_hint()
        def show():
            self.timer=None
            if not w.winfo_viewable():return
            tip=self.tip=tk.Toplevel(w);tip.withdraw();tip.overrideredirect(True)
            ttk.Label(tip,text=HINTS.get(self.locale(),HINTS['zh'])[i],padding=5,relief='solid').pack()
            tip.update_idletasks();x=min(w.winfo_rootx(),w.winfo_screenwidth()-tip.winfo_reqwidth());y=w.winfo_rooty()+w.winfo_height()+2
            tip.geometry(f'+{max(0,x)}+{y}');tip.deiconify()
        # Cancel through the same widget that registered the Tcl command.
        self.timer=self.editor.after(450,show)
    def hide_hint(self):
        if self.timer:self.editor.after_cancel(self.timer);self.timer=None
        if self.tip:self.tip.destroy();self.tip=None
    def start(self):
        if self.bar is None:return
        self.stop();self.value=5
        def step():
            self.bar.place(relx=0,rely=.5,anchor='w');self.bar.delete('all')
            width = max(4, round(self.value * .98))
            self.bar.create_polygon(0,2, 0,0, 2,0, width-2,0, width,0, width,2,
                                    width,4, width,6, width-2,6, 2,6, 0,6, 0,4,
                                    smooth=True, fill='#259654', outline='')
            self.value+=(94-self.value)*.085;self.tick=self.editor.after(110,step)
        self.tick=self.editor.after(200,step)
    def stop(self):
        if self.tick:self.editor.after_cancel(self.tick);self.tick=None
        if self.bar is not None:self.bar.place_forget();self.bar.delete('all')
