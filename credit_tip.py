"""Read-only hover hit testing for the real Windows caption and Tk brand."""
import ctypes as C
from ctypes import wintypes as W
from time import monotonic
from tkinter import font


class ToolInfo(C.Structure):
    _fields_ = [('cbSize', W.UINT), ('uFlags', W.UINT), ('hwnd', W.HWND),
                ('uId', C.c_size_t), ('rect', W.RECT), ('instance', W.HINSTANCE),
                ('text', W.LPWSTR), ('param', W.LPARAM), ('reserved', C.c_void_p)]


# A tracking tool is explicitly positioned and shown; unlike TTF_SUBCLASS it
# installs no input handlers. Standard tooltip windows do not activate.
ADD, UPDATE, ACTIVATE, POSITION = (0x400+n for n in (50, 57, 17, 18))


class CreditTip:
    def __init__(self, root, labels, credit, theme):
        self.root, self.labels, self.credit, self.theme = root, labels, credit, theme
        self.caption_font = font.nametofont('TkCaptionFont', root=root)
        self.api = api = C.WinDLL('user32')
        api.WindowFromPoint.argtypes = [W.POINT]
        api.WindowFromPoint.restype = W.HWND
        api.CreateWindowExW.restype = W.HWND
        api.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        api.SendMessageW.restype = W.LPARAM
        self.hwnd = self.target = self.shown = None
        self.owner = None
        self.since = 0

    def hit(self, owner, x, y):
        api, root = self.api, self.root
        caption = y < root.winfo_rooty()
        if caption:
            rect = W.RECT()
            if not api.GetWindowRect(owner, C.byref(rect)) or not (
                    rect.left <= x < rect.right and rect.top <= y):
                return None
        elif not any(w.winfo_ismapped() and
                     0 <= x-w.winfo_rootx() < w.winfo_width() and
                     0 <= y-w.winfo_rooty() < w.winfo_height() for w in self.labels):
            return None
        # Only test occlusion after the point lies in our candidate geometry.
        actual = api.WindowFromPoint(W.POINT(x, y))
        if actual != owner.value and not api.IsChild(owner, W.HWND(actual)):
            return None
        if caption:
            where = api.SendMessageW(owner, 0x84, 0, (x & 0xffff) | ((y & 0xffff) << 16))
            if where == 3:  # HTSYSMENU
                return 'caption'
            if where == 2:  # HTCAPTION, limited to icon and measured title
                dpi = api.GetDpiForWindow(owner)
                icon = api.GetSystemMetricsForDpi(49, dpi)  # SM_CXSMICON
                end = root.winfo_rootx() + icon + round(8*dpi/96) + self.caption_font.measure(root.title())
                if x < end:
                    return 'caption'
        elif root.winfo_containing(x, y) in self.labels:
            return 'brand'
        return None

    def hide(self):
        if self.shown:
            self.api.SendMessageW(self.hwnd, ACTIVATE, 0, C.addressof(self.info))
            self.shown = None

    def show(self, owner, x, y, content):
        api = self.api
        if not self.hwnd:
            self.hwnd = api.CreateWindowExW(0x08000080, 'tooltips_class32', None,
                W.DWORD(0x80000033), 0, 0, 0, 0, owner, None, None, None)
            if not self.hwnd:
                return
            self.info = ToolInfo(cbSize=C.sizeof(ToolInfo), uFlags=0xa0, hwnd=owner, uId=1)
            if not api.SendMessageW(self.hwnd, ADD, 0, C.addressof(self.info)):
                api.DestroyWindow(W.HWND(self.hwnd)); self.hwnd = None
                return
            C.windll.uxtheme.SetWindowTheme(W.HWND(self.hwnd), '', '')
        self.info.text = content[0]
        dark = content[1] == '深色'
        api.SendMessageW(self.hwnd, 0x413, 0x473930 if dark else 0xffffff, 0)  # background
        api.SendMessageW(self.hwnd, 0x414, 0xfaf5f1 if dark else 0x453120, 0)  # foreground
        api.SendMessageW(self.hwnd, UPDATE, 0, C.addressof(self.info))
        api.SendMessageW(self.hwnd, POSITION, 0, ((x+10) & 0xffff) | (((y+20) & 0xffff) << 16))
        api.SendMessageW(self.hwnd, ACTIVATE, 1, C.addressof(self.info))
        self.shown = content

    def poll(self):
        root = self.root
        target = None
        if root.winfo_ismapped() and root.state() in ('normal', 'zoomed'):
            owner = W.HWND(int(root.tk.call('wm', 'frame', root._w), 16))
            if self.owner != owner.value:
                # Owned tooltip is destroyed by Windows with the old frame.
                self.hwnd = self.shown = self.target = None
                self.owner = owner.value
            x, y = root.winfo_pointerxy()
            target = self.hit(owner, x, y)
        if target != self.target:
            self.hide()
            self.target, self.since = target, monotonic()
        if target and monotonic()-self.since >= .45:
            content = self.credit.get(), self.theme.get()
            if self.shown != content:
                self.show(owner, x, y, content)
