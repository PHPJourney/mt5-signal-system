# ui/license.py
"""授权管理模块"""
import tkinter as tk
from tkinter import ttk, messagebox

from common.i18n import _
from common.tk_scroll import bind_widget_mousewheel
from master.auth_manager import LicenseManager


class LicenseTab:
    """授权管理选项卡"""

    def __init__(self, notebook, app):
        self.app = app
        self.frame = ttk.Frame(notebook)
        notebook.add(self.frame, text=_("TAB_LICENSE"))

        base_dir = app.base_dir
        self.license_manager = LicenseManager(
            str(base_dir / "config" / "licenses.json"),
            str(base_dir / "logs" / "license.log")
        )

        self.create_ui()
        self.refresh_licenses()

    def create_ui(self):
        header = ttk.Frame(self.frame)
        header.pack(fill=tk.X, padx=10, pady=(10, 5))

        ttk.Label(
            header,
            text=_("LICENSE_TITLE"),
            font=('Arial', 14, 'bold')
        ).pack(side=tk.LEFT)

        btn_frame = ttk.Frame(self.frame)
        btn_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Button(
            btn_frame,
            text=_("LICENSE_GENERATE"),
            command=self.generate_license
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            btn_frame,
            text=_("LICENSE_VALIDATE"),
            command=self.validate_license
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            btn_frame,
            text=_("LICENSE_REVOKE"),
            command=self.revoke_license
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            btn_frame,
            text=_("BTN_REFRESH"),
            command=self.refresh_licenses
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            btn_frame,
            text=_("LICENSE_STATS"),
            command=self.show_stats
        ).pack(side=tk.LEFT, padx=3)

        tree_frame = ttk.Frame(self.frame)
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        columns = ("client", "key", "status", "connections", "expire_date")
        self.license_tree = ttk.Treeview(
            tree_frame, columns=columns, show="headings", height=15
        )
        headings = {
            "client": _("LICENSE_CLIENT_NAME"),
            "key": _("LICENSE_KEY"),
            "status": _("LICENSE_STATUS"),
            "connections": _("LICENSE_CONNECTIONS"),
            "expire_date": _("LICENSE_EXPIRE_DATE"),
        }
        widths = {
            "client": 160,
            "key": 360,
            "status": 90,
            "connections": 100,
            "expire_date": 190,
        }
        for column in columns:
            self.license_tree.heading(column, text=headings[column])
            self.license_tree.column(column, width=widths[column], anchor=tk.W)

        scrollbar = ttk.Scrollbar(
            tree_frame, orient="vertical", command=self.license_tree.yview
        )
        self.license_tree.configure(yscrollcommand=scrollbar.set)
        self.license_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        bind_widget_mousewheel(self.license_tree)

    def refresh_licenses(self):
        for item in self.license_tree.get_children():
            self.license_tree.delete(item)

        try:
            licenses = self.license_manager.list_licenses()
            for lic in licenses:
                self.license_tree.insert(
                    '', tk.END,
                    values=(
                        lic.get('client_name', ''),
                        lic.get('license_key', ''),
                        lic.get('status', ''),
                        lic.get('connections', ''),
                        lic.get('expire_date', ''),
                    )
                )
        except Exception as e:
            messagebox.showerror(_("MSG_ERROR"), str(e))

    def generate_license(self):
        dialog = tk.Toplevel(self.frame)
        dialog.title(_("LICENSE_GENERATE"))
        dialog.geometry("420x300")
        dialog.transient(self.frame)
        dialog.grab_set()

        ttk.Label(dialog, text=_("LICENSE_CLIENT_NAME")).pack(pady=(12, 3))
        name_var = tk.StringVar()
        ttk.Entry(dialog, textvariable=name_var, width=42).pack(pady=3)

        ttk.Label(dialog, text=_("LICENSE_DAYS")).pack(pady=(8, 3))
        days_var = tk.StringVar(value="365")
        ttk.Entry(dialog, textvariable=days_var, width=42).pack(pady=3)

        ttk.Label(dialog, text=_("LICENSE_MAX_CONNECTIONS")).pack(pady=(8, 3))
        conn_var = tk.StringVar(value="1")
        ttk.Entry(dialog, textvariable=conn_var, width=42).pack(pady=3)

        result_label = ttk.Label(dialog, text="", wraplength=390, foreground="blue")
        result_label.pack(pady=10)

        def do_generate():
            name = name_var.get().strip()
            if not name:
                messagebox.showwarning(_("MSG_WARNING"), _("LICENSE_ENTER_NAME"))
                return
            try:
                days = int(days_var.get())
                max_conn = int(conn_var.get())
            except ValueError:
                messagebox.showerror(_("MSG_ERROR"), _("LICENSE_INVALID_NUMBER"))
                return

            try:
                key = self.license_manager.generate_license_key(name, days, max_conn)
                result_label.config(text=f"{_('LICENSE_KEY')}: {key}")
                self.refresh_licenses()
            except Exception as e:
                messagebox.showerror(_("MSG_ERROR"), str(e))

        ttk.Button(dialog, text=_("LICENSE_GENERATE"), command=do_generate).pack(pady=4)
        ttk.Button(dialog, text=_("MENU_EXIT"), command=dialog.destroy).pack(pady=4)

    def validate_license(self):
        selected = self.license_tree.selection()
        default_key = ""
        if selected:
            default_key = self.license_tree.item(selected[0])['values'][1]

        dialog = tk.Toplevel(self.frame)
        dialog.title(_("LICENSE_VALIDATE"))
        dialog.geometry("480x300")
        dialog.transient(self.frame)
        dialog.grab_set()

        ttk.Label(dialog, text=_("LICENSE_KEY")).pack(pady=(12, 3))
        key_var = tk.StringVar(value=default_key)
        ttk.Entry(dialog, textvariable=key_var, width=58).pack(pady=3)

        result_text = tk.Text(dialog, height=9, width=58)
        result_text.pack(pady=10)

        def do_validate():
            key = key_var.get().strip()
            if not key:
                return
            result = self.license_manager.validate_license(key)
            result_text.delete(1.0, tk.END)
            if result.get('valid'):
                result_text.insert(tk.END, f"✓ {_('LICENSE_VALID')}\n\n")
                for name, value in result.get('data', {}).items():
                    result_text.insert(tk.END, f"{name}: {value}\n")
            else:
                result_text.insert(
                    tk.END,
                    f"✗ {_('LICENSE_INVALID')}\n{result.get('message', 'Unknown')}\n"
                )

        ttk.Button(dialog, text=_("LICENSE_VALIDATE"), command=do_validate).pack(pady=4)
        ttk.Button(dialog, text=_("MENU_EXIT"), command=dialog.destroy).pack(pady=4)

    def revoke_license(self):
        selected = self.license_tree.selection()
        if not selected:
            messagebox.showwarning(_("MSG_WARNING"), _("LICENSE_SELECT_FIRST"))
            return
        license_key = self.license_tree.item(selected[0])['values'][1]
        if not messagebox.askyesno(_("LICENSE_REVOKE"), _("LICENSE_REVOKE_CONFIRM")):
            return
        try:
            if self.license_manager.revoke_license(license_key):
                self.refresh_licenses()
            else:
                messagebox.showerror(_("MSG_ERROR"), _("LICENSE_REVOKE_FAILED"))
        except Exception as e:
            messagebox.showerror(_("MSG_ERROR"), str(e))

    def show_stats(self):
        try:
            licenses = self.license_manager.list_licenses()
            total = len(licenses)
            active = sum(1 for lic in licenses if lic.get('status') == 'active')
            expired = sum(1 for lic in licenses if lic.get('status') == 'expired')
            revoked = sum(1 for lic in licenses if lic.get('status') == 'revoked')
            messagebox.showinfo(
                _("LICENSE_STATS"),
                f"{_('LICENSE_TOTAL')}: {total}\n"
                f"{_('LICENSE_ACTIVE')}: {active}\n"
                f"{_('LICENSE_EXPIRED')}: {expired}\n"
                f"{_('LICENSE_REVOKED')}: {revoked}"
            )
        except Exception as e:
            messagebox.showerror(_("MSG_ERROR"), str(e))
