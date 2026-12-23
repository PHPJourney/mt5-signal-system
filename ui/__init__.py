# ui/__init__.py
from .dashboard import DashboardTab
from .master_config import MasterConfigTab
from .slave_config import SlaveConfigTab
from .monitoring import MonitoringTab
from .logs import LogsTab
from .license import LicenseTab
from .live_data import LiveDataTab

__all__ = [
    'DashboardTab',
    'MasterConfigTab', 
    'SlaveConfigTab',
    'LicenseTab',
    'LiveDataTab',
    'MonitoringTab',
    'LogsTab'
]
