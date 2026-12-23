# ui/live_data.py
"""订单 / 持仓 / 历史 数据面板（读取 Master/Slave 服务写入的状态快照）"""
import json
import time
import tkinter as tk
from tkinter import ttk
from pathlib import Path

from common.i18n import _
from common.tk_scroll import bind_widget_mousewheel


class LiveDataTab:
    """订单 / 持仓 / 历史成交实时数据面板"""

    def __init__(self, notebook, app):
        self.app = app
        self.mode = getattr(app, 'mode', 'unified')
        self.frame = ttk.Frame(notebook)
        notebook.add(self.frame, text=_("TAB_LIVE_DATA"))

        if self.mode == 'master':
            self.roles = ['master']
        elif self.mode == 'slave':
            self.roles = ['slave']
        else:
            self.roles = ['master', 'slave']

        self.role_var = tk.StringVar(value=self.roles[0])
        self.status_var = tk.StringVar(value="等待数据...")

        self.create_ui()
        self.refresh_status()

    def create_ui(self):
        top = ttk.Frame(self.frame)
        top.pack(fill=tk.X, padx=10, pady=(10, 5))

        ttk.Label(top, text="数据来源:").pack(side=tk.LEFT)
        if len(self.roles) > 1:
            role_combo = ttk.Combobox(
                top, textvariable=self.role_var, values=self.roles,
                width=10, state="readonly"
            )
            role_combo.pack(side=tk.LEFT, padx=5)
            role_combo.bind('<<ComboboxSelected>>', lambda e: self.refresh_status())
        else:
            ttk.Label(top, text=self.roles[0]).pack(side=tk.LEFT, padx=5)

        ttk.Button(top, text=_("BTN_REFRESH"), command=self.refresh_status).pack(side=tk.LEFT, padx=5)
        ttk.Label(top, textvariable=self.status_var, foreground="gray").pack(side=tk.RIGHT)

        account_frame = ttk.LabelFrame(self.frame, text="账户信息", padding=8)
        account_frame.pack(fill=tk.X, padx=10, pady=5)

        self.account_vars = {}
        fields = [
            ('login', '账号'), ('server', '服务器'), ('company', '券商'),
            ('balance', '余额'), ('equity', '净值'), ('margin', '已用预付款'),
            ('margin_free', '可用预付款'), ('margin_level', '预付款比例'),
            ('profit', '浮动盈亏'), ('credit', '信用'), ('leverage', '杠杆'),
            ('currency', '币种'),
            ('mqtt_rtt_ms', 'MQTT延迟'), ('broker_tcp_ms', 'Broker TCP'),
            ('server_http_ms', '服务器延迟'), ('mt5_api_ms', 'MT5延迟'),
            ('signal_latency_ms', '信号延迟'),
        ]
        for idx, (key, label) in enumerate(fields):
            r, c = divmod(idx, 4)
            ttk.Label(account_frame, text=f"{label}:").grid(row=r, column=c * 2, sticky=tk.W, padx=4, pady=2)
            var = tk.StringVar(value="-")
            ttk.Label(account_frame, textvariable=var, foreground="navy").grid(
                row=r, column=c * 2 + 1, sticky=tk.W, padx=4, pady=2
            )
            self.account_vars[key] = var

        tables_frame = ttk.Frame(self.frame)
        tables_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.orders_tree, self.positions_tree, self.history_tree = self._build_tables(tables_frame)

    def _build_tables(self, parent):
        notebook = ttk.Notebook(parent)
        notebook.pack(fill=tk.BOTH, expand=True)

        orders_frame = ttk.Frame(notebook)
        positions_frame = ttk.Frame(notebook)
        history_frame = ttk.Frame(notebook)
        notebook.add(orders_frame, text="挂单 (Orders)")
        notebook.add(positions_frame, text="持仓 (Positions)")
        notebook.add(history_frame, text="历史成交 (History)")

        orders_columns = [
            ('ticket', '单号', 90), ('symbol', '品种', 90), ('type_name', '类型', 90),
            ('volume', '手数', 70), ('price_open', '挂单价格', 95), ('sl', '止损', 85),
            ('tp', '止盈', 85), ('magic', 'Magic', 80), ('comment', '注释', 120),
            ('time', '时间', 150),
        ]
        positions_columns = [
            ('ticket', '单号', 90), ('symbol', '品种', 90), ('type_name', '方向', 70),
            ('volume', '手数', 70), ('price_open', '开仓价', 95), ('price_current', '现价', 95),
            ('sl', '止损', 85), ('tp', '止盈', 85), ('profit', '浮动盈亏', 95),
            ('swap', '库存费', 80), ('magic', 'Magic', 80), ('comment', '注释', 110),
            ('time', '时间', 150),
        ]
        history_columns = [
            ('time', '时间', 150), ('symbol', '品种', 90), ('entry_name', '方向', 70),
            ('type', '类型', 60), ('volume', '手数', 70), ('price', '成交价', 95),
            ('profit', '盈亏', 95), ('commission', '手续费', 85), ('swap', '库存费', 80),
            ('deal', 'Deal', 85), ('position_id', '持仓ID', 95),
        ]

        orders_tree = self._create_tree(orders_frame, orders_columns)
        positions_tree = self._create_tree(positions_frame, positions_columns)
        history_tree = self._create_tree(history_frame, history_columns)
        return orders_tree, positions_tree, history_tree

    @staticmethod
    def _create_tree(parent, columns):
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True)
        names = [c[0] for c in columns]
        tree = ttk.Treeview(frame, columns=names, show="headings", height=12)
        for key, title, width in columns:
            tree.heading(key, text=title)
            tree.column(key, width=width, anchor=tk.W)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        bind_widget_mousewheel(tree)
        return tree

    @staticmethod
    def _format_number(value):
        if isinstance(value, (int, float)):
            return f"{value:.2f}"
        return str(value)

    @staticmethod
    def _format_time(value):
        try:
            timestamp = float(value)
            if timestamp <= 0:
                return '-'
            return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(timestamp))
        except Exception:
            return str(value)

    def _state_path(self, role):
        return Path(self.app.base_dir) / 'logs' / f'{role}_state.json'

    def refresh_status(self):
        role = self.role_var.get()
        path = self._state_path(role)
        if not path.exists():
            self.status_var.set(f"暂无 {role} 状态数据（请启动对应服务）")
            self._clear_tables()
            for var in self.account_vars.values():
                var.set('-')
            return

        try:
            with open(path, 'r', encoding='utf-8') as f:
                state = json.load(f)
        except Exception as e:
            self.status_var.set(f"读取状态失败: {e}")
            return

        updated = self._format_time(state.get('timestamp', 0))
        self.status_var.set(f"最后更新: {updated}")

        account = state.get('account', {}) or {}
        latency = state.get('latency', {}) or {}
        latency_keys = {'mqtt_rtt_ms', 'broker_tcp_ms', 'server_http_ms', 'mt5_api_ms', 'signal_latency_ms'}
        for key, var in self.account_vars.items():
            if key in latency_keys:
                value = latency.get(key)
                var.set(f"{float(value):.1f} ms" if isinstance(value, (int, float)) else '-')
                continue
            value = account.get(key, '-')
            if key in ('balance', 'equity', 'margin', 'margin_free', 'profit', 'credit'):
                var.set(self._format_number(value))
            elif key == 'margin_level':
                var.set(f"{float(value):.2f}%" if isinstance(value, (int, float)) else str(value))
            else:
                var.set(str(value))

        self._fill_tree(self.orders_tree, state.get('orders', []) or [], [
            'ticket', 'symbol', 'type_name', 'volume', 'price_open', 'sl', 'tp',
            'magic', 'comment', 'time',
        ], time_fields=('time',), number_fields=('volume', 'price_open', 'sl', 'tp'))

        self._fill_tree(self.positions_tree, state.get('positions', []) or [], [
            'ticket', 'symbol', 'type_name', 'volume', 'price_open', 'price_current',
            'sl', 'tp', 'profit', 'swap', 'magic', 'comment', 'time',
        ], time_fields=('time',), number_fields=('volume', 'price_open', 'price_current', 'sl', 'tp', 'profit', 'swap'))

        self._fill_tree(self.history_tree, state.get('history', []) or [], [
            'time', 'symbol', 'entry_name', 'type', 'volume', 'price', 'profit',
            'commission', 'swap', 'deal', 'position_id',
        ], time_fields=('time',), number_fields=('volume', 'price', 'profit', 'commission', 'swap'))

    @staticmethod
    def _fill_tree(tree, rows, fields, time_fields=(), number_fields=()):
        for item in tree.get_children():
            tree.delete(item)
        for row in rows:
            values = []
            for field in fields:
                value = row.get(field, '')
                if field in time_fields:
                    value = LiveDataTab._format_time(value)
                elif field in number_fields:
                    value = LiveDataTab._format_number(value)
                values.append(value)
            tree.insert('', tk.END, values=values)

    def _clear_tables(self):
        for tree in (self.orders_tree, self.positions_tree, self.history_tree):
            for item in tree.get_children():
                tree.delete(item)
