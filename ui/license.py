# ui/license.py
"""授权状态模块（后台统一授权，客户端只读查询）"""
import json
import tkinter as tk
import urllib.error
import urllib.request
from tkinter import ttk, messagebox

from common.i18n import _
from common.utils import get_machine_code


def normalize_auth_server(server: str) -> str:
    """把用户填写的授权服务器规范化为可用的 Auth Proxy 地址。"""
    value = (server or '').strip().rstrip('/')
    if not value:
        return value
    if not value.lower().startswith(('http://', 'https://')):
        value = 'https://' + value
    try:
        from urllib.parse import urlparse
        parsed = urlparse(value)
        if parsed.netloc.lower() in ('trademind.work', 'www.trademind.work') and parsed.path in ('', '/'):
            value += '/auth-proxy'
    except Exception:
        pass
    return value


class LicenseTab:
    """授权状态选项卡"""

    def __init__(self, notebook, app):
        self.app = app
        self.frame = ttk.Frame(notebook)
        notebook.add(self.frame, text=_("TAB_LICENSE"))

        self.create_ui()
        self.auto_fill_account()
        self.frame.after(500, self.verify_license)

    def _proxy_url(self):
        config_name = 'slave_config' if getattr(self.app, 'mode', 'unified') == 'slave' else 'master_config'
        config = self.app.config_manager.load_config(config_name)
        return config.get('account_reporter', {}).get('proxy_url', 'https://trademind.work/auth-proxy')

    def create_ui(self):
        header = ttk.Frame(self.frame)
        header.pack(fill=tk.X, padx=10, pady=(10, 5))
        ttk.Label(header, text=_("LICENSE_TITLE"), font=('Arial', 14, 'bold')).pack(side=tk.LEFT)

        form = ttk.LabelFrame(self.frame, text=_("LICENSE_VERIFY"), padding=10)
        form.pack(fill=tk.X, padx=10, pady=5)

        row = 0
        ttk.Label(form, text=_("LICENSE_SERVER")).grid(row=row, column=0, sticky=tk.W, pady=3)
        self.server_var = tk.StringVar(value=self._proxy_url())
        ttk.Entry(form, textvariable=self.server_var, width=50).grid(row=row, column=1, padx=5, sticky=tk.W)
        row += 1

        ttk.Label(form, text=_("LICENSE_ACCOUNT")).grid(row=row, column=0, sticky=tk.W, pady=3)
        self.account_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.account_var, width=30).grid(row=row, column=1, padx=5, sticky=tk.W)
        row += 1

        ttk.Label(form, text=_("LICENSE_REDEEM_CODE")).grid(row=row, column=0, sticky=tk.W, pady=3)
        self.redeem_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.redeem_var, width=30).grid(row=row, column=1, padx=5, sticky=tk.W)
        ttk.Button(form, text=_("LICENSE_REDEEM"), command=self.redeem_license).grid(
            row=row, column=2, sticky=tk.W, padx=5, pady=3
        )
        row += 1

        ttk.Button(form, text=_("LICENSE_VERIFY"), command=self.verify_license).grid(
            row=row, column=1, sticky=tk.W, padx=5, pady=5
        )

        result = ttk.LabelFrame(self.frame, text=_("LICENSE_STATUS"), padding=10)
        result.pack(fill=tk.X, padx=10, pady=5)

        self.status_var = tk.StringVar(value="-")
        self.status_label = ttk.Label(result, textvariable=self.status_var, font=('Arial', 12, 'bold'))
        self.status_label.grid(row=0, column=0, sticky=tk.W, pady=3)

        self.expire_var = tk.StringVar(value="-")
        ttk.Label(result, text=f"{_('LICENSE_EXPIRE_DATE')}:").grid(row=1, column=0, sticky=tk.W, pady=3)
        ttk.Label(result, textvariable=self.expire_var).grid(row=1, column=1, sticky=tk.W, pady=3)

        self.message_var = tk.StringVar(value="-")
        ttk.Label(result, text=f"{_('LICENSE_MESSAGE')}:").grid(row=2, column=0, sticky=tk.W, pady=3)
        ttk.Label(result, textvariable=self.message_var, wraplength=600).grid(row=2, column=1, sticky=tk.W, pady=3)

        self.checked_var = tk.StringVar(value="-")
        ttk.Label(result, text=f"{_('LICENSE_LAST_CHECK')}:").grid(row=3, column=0, sticky=tk.W, pady=3)
        ttk.Label(result, textvariable=self.checked_var).grid(row=3, column=1, sticky=tk.W, pady=3)

        tip = ttk.Label(
            self.frame,
            text="授权由后台服务器统一发放和管理；客户输入后台生成的授权兑换码即可绑定/延长当前 MT5 账号授权。",
            foreground="gray"
        )
        tip.pack(anchor=tk.W, padx=12, pady=5)

    def auto_fill_account(self):
        try:
            terminals = self.app.mt5_detector.detect_terminals()
            if terminals:
                login = terminals[0].get('login', '')
                if login and login != '未知':
                    self.account_var.set(login)
        except Exception:
            pass

    def verify_license(self):
        import time
        server = normalize_auth_server(self.server_var.get())
        account_text = self.account_var.get().strip()
        if not server:
            messagebox.showwarning(_("MSG_WARNING"), _("LICENSE_NO_ACCOUNT"))
            return
        if not account_text.isdigit():
            messagebox.showwarning(_("MSG_WARNING"), _("LICENSE_NO_ACCOUNT"))
            return

        url = f"{server}/mt5/verify"
        payload = json.dumps({
            'account': int(account_text),
            'ea': 'TradeMind-Follow-System-trademind-follow',
        }).encode('utf-8')
        request = urllib.request.Request(
            url, data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        try:
            with urllib.request.urlopen(request, timeout=6) as response:
                data = json.loads(response.read().decode('utf-8'))
        except Exception as e:
            self.status_var.set(_("LICENSE_STATUS_INVALID"))
            self.status_label.config(foreground="red")
            self.expire_var.set("-")
            self.message_var.set(str(e))
            self.checked_var.set(time.strftime('%Y-%m-%d %H:%M:%S'))
            return

        authorized = bool(data.get('authorized'))
        status = data.get('status', 'unknown')
        if authorized:
            self.status_var.set(_("LICENSE_STATUS_VALID"))
            self.status_label.config(foreground="green")
        elif status == 'expired':
            self.status_var.set(_("LICENSE_STATUS_EXPIRED"))
            self.status_label.config(foreground="red")
        else:
            self.status_var.set(_("LICENSE_STATUS_INVALID"))
            self.status_label.config(foreground="red")

        self.expire_var.set(data.get('expire_date') or '-')
        self.message_var.set(data.get('message') or '-')
        self.checked_var.set(time.strftime('%Y-%m-%d %H:%M:%S'))

    def redeem_license(self):
        import time
        server = normalize_auth_server(self.server_var.get())
        account_text = self.account_var.get().strip()
        code = self.redeem_var.get().strip().upper()
        if not server:
            messagebox.showwarning(_("MSG_WARNING"), _("LICENSE_NO_ACCOUNT"))
            return
        if not account_text.isdigit():
            messagebox.showwarning(_("MSG_WARNING"), _("LICENSE_NO_ACCOUNT"))
            return
        if not code:
            messagebox.showwarning(_("MSG_WARNING"), _("LICENSE_ENTER_CODE"))
            return

        url = f"{server}/api/redeem"
        payload = json.dumps({
            'code': code,
            'account': int(account_text),
            'machineCode': get_machine_code(),
        }).encode('utf-8')
        request = urllib.request.Request(
            url, data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                data = json.loads(response.read().decode('utf-8'))
        except Exception as e:
            messagebox.showerror(_("MSG_ERROR"), f"{_('LICENSE_REDEEM_FAILED')}: {e}")
            return

        if data.get('ok'):
            expire = data.get('expire_date') or data.get('valid_until') or '-'
            messagebox.showinfo(
                _("MSG_SUCCESS"),
                f"{_('LICENSE_REDEEM_SUCCESS')}\n{_('LICENSE_EXPIRE_DATE')}: {expire}"
            )
            self.redeem_var.set('')
            self.verify_license()
        else:
            messagebox.showerror(_("MSG_ERROR"), data.get('message') or _("LICENSE_REDEEM_FAILED"))
