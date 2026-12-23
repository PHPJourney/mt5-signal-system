"""Tkinter 鼠标滚轮 / macOS 触控板滚动支持（兼容 Tk 8.6 与 Tk 9）"""
import sys
import tkinter as tk


def _tk_major():
    try:
        return int(tk.TkVersion)
    except Exception:
        return 8


def _supports_touchpad():
    return sys.platform == 'darwin' and _tk_major() >= 9


def _safe_bind(widget, sequence, func, bind_all=False):
    try:
        if bind_all:
            widget.bind_all(sequence, func, add="+")
        else:
            widget.bind(sequence, func, add="+")
    except tk.TclError:
        pass


def _wheel_units(event):
    """将鼠标滚轮事件转换为滚动单位（正数向下，负数向上）"""
    num = getattr(event, 'num', None)
    if num == 4:
        return -1
    if num == 5:
        return 1
    delta = getattr(event, 'delta', 0) or 0
    if not delta:
        return 0
    if _tk_major() >= 9:
        # Tk 9 的滚轮 delta 与内置绑定保持一致：delta / -40
        return -float(delta) / 40.0
    if sys.platform == 'darwin':
        return -float(delta) if abs(delta) < 120 else -float(delta) / 40.0
    if abs(delta) >= 120:
        return -float(int(delta / 120)) * 3
    return -1 if delta > 0 else 1


def _touchpad_units(event):
    """解析 Tk 9 macOS 触控板 <TouchpadScroll> 事件（%D 编码 dx/dy）"""
    raw = getattr(event, 'delta', 0) or 0
    try:
        raw = int(float(raw))
    except Exception:
        return 0
    dy = raw & 0xffff
    if dy >= 0x8000:
        dy -= 0x10000
    return -float(dy)


def _pointer_inside(widget):
    try:
        if not widget.winfo_viewable():
            return False
        px, py = widget.winfo_pointerxy()
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        w, h = widget.winfo_width(), widget.winfo_height()
        return x <= px < x + w and y <= py < y + h
    except Exception:
        return False


def bind_canvas_mousewheel(canvas):
    """让 Canvas 区域响应滚轮/触控板（包括其内部子控件）"""
    def on_wheel(event):
        if not _pointer_inside(canvas):
            return
        units = _wheel_units(event)
        if units:
            canvas.yview_scroll(units, "units")
        return "break"

    def on_touchpad(event):
        if not _pointer_inside(canvas):
            return
        units = _touchpad_units(event)
        if units:
            canvas.yview_scroll(units, "units")
        return "break"

    _safe_bind(canvas, "<MouseWheel>", on_wheel, bind_all=True)
    if _supports_touchpad():
        _safe_bind(canvas, "<TouchpadScroll>", on_touchpad, bind_all=True)
    _safe_bind(canvas, "<Button-4>", on_wheel, bind_all=True)
    _safe_bind(canvas, "<Button-5>", on_wheel, bind_all=True)
    return on_wheel


def bind_widget_mousewheel(widget):
    """让 Treeview / Text / Listbox 等控件响应滚轮/触控板"""
    def on_wheel(event):
        units = _wheel_units(event)
        if units:
            widget.yview_scroll(units, "units")
        return "break"

    def on_touchpad(event):
        units = _touchpad_units(event)
        if units:
            widget.yview_scroll(units, "units")
        return "break"

    _safe_bind(widget, "<MouseWheel>", on_wheel)
    if _supports_touchpad():
        _safe_bind(widget, "<TouchpadScroll>", on_touchpad)
    _safe_bind(widget, "<Button-4>", on_wheel)
    _safe_bind(widget, "<Button-5>", on_wheel)
    return on_wheel
