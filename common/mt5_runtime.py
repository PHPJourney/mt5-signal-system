"""MetaTrader 5 运行时解析工具

Windows 原生环境直接使用 MetaTrader5 Python 模块；
macOS 上的 MT5 客户端运行在 Wine 中，从 Wine 进程和 Wine prefix
解析终端与账号信息，不依赖 macOS 原生客户端。
"""

import os
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional

IS_MACOS = sys.platform == 'darwin'
IS_WINDOWS = sys.platform.startswith('win')

TERMINAL_EXE_NAMES = ('terminal64.exe', 'terminal.exe')


def get_mt5_module():
    """返回 MetaTrader5 模块，当前平台没有可用模块时返回 None。"""
    try:
        import MetaTrader5 as mt5
    except Exception:
        return None
    return mt5


def mt5_platform() -> str:
    if get_mt5_module() is not None:
        return 'windows'
    if IS_MACOS and (find_wine_terminal_path() or find_wine_terminal_processes()):
        return 'wine'
    return 'unavailable'


def mt5_unavailable_message() -> str:
    if IS_MACOS:
        return (
            'macOS 无法加载 MetaTrader5 Python 模块；'
            '本机 MT5 客户端通过 Wine 运行，管理面板可识别其终端信息。'
            'Master/Slave 交易服务需要在 Windows 环境中运行。'
        )
    return '未安装 MetaTrader5 Python 模块，请运行 pip install -r requirements.txt'


def find_wine_binary() -> Optional[Path]:
    """查找可用的 Wine 可执行文件（优先 MetaTrader 5.app 内置 Wine）。"""
    env_wine = os.environ.get('WINE_BIN')
    if env_wine and Path(env_wine).is_file():
        return Path(env_wine)

    app_candidates = [
        Path('/Applications/MetaTrader 5.app/Contents/SharedSupport/wine/bin/wine'),
        Path.home() / 'Applications/MetaTrader 5.app/Contents/SharedSupport/wine/bin/wine',
    ]
    for candidate in app_candidates:
        if candidate.is_file():
            return candidate

    for command in ('wine', 'wine64'):
        resolved = shutil.which(command)
        if resolved:
            return Path(resolved)

    return None


def get_wine_prefix_for_mt5() -> Optional[Path]:
    """返回 MT5 客户端所在 Wine prefix（供主从服务共用同一 prefix）。"""
    preferred = Path.home() / 'Library' / 'Application Support' / 'net.metaquotes.wine.metatrader5'
    if preferred.is_dir():
        return preferred
    prefixes = get_wine_prefixes()
    return prefixes[0] if prefixes else None


def to_wine_path(path: Path) -> str:
    """把 macOS 绝对路径转换成 Wine 内部 Z: 盘路径。"""
    resolved = Path(path).resolve()
    return 'Z:' + str(resolved).replace('/', '\\')


def build_wine_env(prefix: Optional[Path] = None) -> Dict[str, str]:
    """构造运行 Windows 版主从服务所需的环境变量。"""
    env = os.environ.copy()
    wine_prefix = prefix or get_wine_prefix_for_mt5()
    if wine_prefix:
        env['WINEPREFIX'] = str(wine_prefix)
    env.setdefault('WINEDEBUG', '-all')
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'
    wine_binary = find_wine_binary()
    if wine_binary:
        wine_bin_dir = str(wine_binary.parent)
        env['PATH'] = wine_bin_dir + os.pathsep + env.get('PATH', '')
    return env


def get_wine_prefixes() -> List[Path]:
    """返回本机可能存放 MT5 客户端的 Wine prefix 目录。"""
    prefixes: List[Path] = []

    app_support = Path.home() / 'Library' / 'Application Support'
    if app_support.exists():
        for candidate in sorted(app_support.glob('net.metaquotes.wine*')):
            if candidate.is_dir():
                prefixes.append(candidate)

    default_wine = Path.home() / '.wine'
    if default_wine.is_dir():
        prefixes.append(default_wine)

    return prefixes


def _windows_path_to_wine(prefix: Path, windows_path: str) -> Optional[Path]:
    match = re.match(r'^([A-Za-z]):[\\/](.*)$', windows_path.strip().strip('"'))
    if not match:
        return None
    drive = match.group(1).lower()
    rest = match.group(2).replace('\\', '/')
    return prefix / 'drive_c' / rest if drive == 'c' else prefix / 'dosdevices' / f'{drive}:' / rest


def find_wine_terminal_path(process_cmdline: str = '') -> Optional[Path]:
    """在本机 Wine prefix 中解析 MT5 终端可执行文件路径。"""
    prefixes = get_wine_prefixes()

    if process_cmdline:
        for token in re.findall(r'"([^"]+)"|\'([^\']+)\'|(\S+)', process_cmdline):
            candidate = next((t for t in token if t), '')
            if any(name in candidate.lower() for name in TERMINAL_EXE_NAMES):
                for prefix in prefixes:
                    resolved = _windows_path_to_wine(prefix, candidate)
                    if resolved and resolved.is_file():
                        return resolved

    relative_candidates = [
        'drive_c/Program Files/MetaTrader 5/terminal64.exe',
        'drive_c/Program Files/MetaTrader 5/terminal.exe',
        'drive_c/Program Files (x86)/MetaTrader 5/terminal64.exe',
    ]
    for prefix in prefixes:
        for relative in relative_candidates:
            candidate = prefix / relative
            if candidate.is_file():
                return candidate

    return None


def find_wine_terminal_processes() -> List[Dict]:
    """查找通过 Wine 运行的 MT5 终端进程。"""
    try:
        import psutil
    except Exception:
        return []

    found: List[Dict] = []
    for proc in psutil.process_iter(['pid', 'name', 'exe', 'cmdline']):
        try:
            info = proc.info
            name = (info.get('name') or '')
            cmdline = info.get('cmdline') or []
            cmdline_text = ' '.join(str(part) for part in cmdline)
            lowered = f'{name.lower()} {cmdline_text.lower()}'
            if not any(exe_name in lowered for exe_name in TERMINAL_EXE_NAMES):
                continue

            exe = info.get('exe') or ''
            is_wine = (
                IS_MACOS
                or 'wine' in name.lower()
                or '/wine/' in exe.replace('\\', '/')
                or 'SharedSupport/wine' in exe
            )
            if not is_wine:
                continue

            found.append({
                'pid': proc.pid,
                'name': name,
                'exe': exe,
                'cmdline': cmdline_text,
            })
        except Exception:
            continue

    return found


def decode_text_file(path: Path) -> str:
    """读取 MT5 配置文件（UTF-16 LE / UTF-8）。"""
    raw = path.read_bytes()
    for encoding in ('utf-16-le', 'utf-8-sig', 'utf-8'):
        try:
            text = raw.decode(encoding)
            if '\x00' not in text[:200]:
                return text
        except Exception:
            continue
    return raw.decode('utf-8', errors='ignore')


def parse_terminal_config(terminal_path: Optional[Path]) -> Dict[str, str]:
    """从 MT5 终端的 config/common.ini 解析账号、服务器和券商信息。"""
    result = {'broker': '', 'login': '', 'server': ''}
    if not terminal_path:
        return result

    config_dir = Path(terminal_path).parent / 'config'
    common_ini = config_dir / 'common.ini'
    if common_ini.is_file():
        try:
            text = decode_text_file(common_ini)
            for line in text.splitlines():
                if '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key = key.strip().lstrip('\ufeff')
                value = value.strip()
                if not value:
                    continue
                if key == 'Login' and not result['login']:
                    result['login'] = value
                elif key in ('Server', 'ServerName') and not result['server']:
                    result['server'] = value
                elif key in ('Company', 'Broker') and not result['broker']:
                    result['broker'] = value
        except Exception:
            pass

    return result


def parse_terminal_cmdline(cmdline_text: str) -> Dict[str, str]:
    result = {'login': '', 'server': ''}
    server_match = re.search(r'/server:([^\s"]+)', cmdline_text, re.IGNORECASE)
    if server_match:
        result['server'] = server_match.group(1)
    login_match = re.search(r'/login:(\d+)', cmdline_text, re.IGNORECASE)
    if login_match:
        result['login'] = login_match.group(1)
    return result
