# services/process_manager.py
"""进程管理服务"""
import os
import subprocess
import sys
import threading
import time
import psutil
from pathlib import Path
from common.mt5_runtime import (
    build_wine_env,
    find_wine_binary,
    to_wine_path,
)


class ProcessManager:
    """管理 Master 和 Slave 进程"""
    
    def __init__(self, base_dir):
        self.base_dir = Path(base_dir)
        self.master_process = None
        self.slave_process = None
        self.master_running = False
        self.slave_running = False
        self._service_pty_fds = {}

    def _find_service_processes(self, name: str):
        """查找当前安装目录下运行中的服务进程（兼容 Wine 多进程）"""
        exe_token = f"{name.lower()}.exe"
        base = str(self.base_dir).lower().rstrip('/')
        found = []
        own_pid = os.getpid()
        for proc in psutil.process_iter(['pid', 'cmdline']):
            try:
                if proc.pid == own_pid:
                    continue
                args = proc.info.get('cmdline') or []
                for arg in args[:2]:
                    normalized = str(arg).lower().replace('\\', '/')
                    if normalized.endswith('/' + exe_token) and base in normalized:
                        found.append(proc)
                        break
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return found

    def _kill_service_processes(self, name: str):
        procs = self._find_service_processes(name)
        for proc in procs:
            try:
                proc.terminate()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        gone, alive = psutil.wait_procs(procs, timeout=3)
        for proc in alive:
            try:
                proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    @staticmethod
    def _drain_pty(master_fd, log_path):
        try:
            with open(log_path, 'ab') as log_file:
                while True:
                    try:
                        data = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    log_file.write(data)
                    log_file.flush()
        finally:
            try:
                os.close(master_fd)
            except OSError:
                pass
    
    def _check_process_alive(self, process):
        """
        检查进程是否仍然存活
        
        Args:
            process: subprocess.Popen 对象
            
        Returns:
            bool: True=进程存活, False=进程已退出
        """
        if process is None:
            return False
        
        # poll() 返回 None 表示进程仍在运行
        # 返回退出码表示进程已退出
        return process.poll() is None
    
    def _kill_process_tree(self, pid, timeout=5):
        """
        强制终止进程及其所有子进程
        
        Args:
            pid: 进程 ID
            timeout: 等待超时时间（秒）
        """
        try:
            parent = psutil.Process(pid)
            
            # 获取所有子进程
            children = parent.children(recursive=True)
            
            # 先终止子进程
            for child in children:
                try:
                    child.terminate()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            
            # 等待子进程结束
            gone, alive = psutil.wait_procs(children, timeout=timeout)
            
            # 强制杀死仍然存活的子进程
            for p in alive:
                try:
                    p.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            
            # 终止父进程
            parent.terminate()
            
            # 等待父进程结束
            try:
                parent.wait(timeout=timeout)
            except psutil.TimeoutExpired:
                parent.kill()
                
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    
    def _launch_service(self, exe_path: Path, config_path: Path, name: str):
        if sys.platform == 'darwin' and exe_path.suffix.lower() == '.exe':
            wine_binary = find_wine_binary()
            if not wine_binary:
                raise RuntimeError('未找到 Wine；请安装 MetaTrader 5.app 或 wine 命令')
            log_path = self.base_dir / 'logs' / f'{name}_service.out'
            log_path.parent.mkdir(parents=True, exist_ok=True)
            command = [
                str(wine_binary),
                str(exe_path),
                '--config',
                to_wine_path(config_path),
            ]
            # Wine 下需要一个控制台（PTY），否则 Windows Python 的 GBK stdout 无法输出 emoji
            import pty
            master_fd, slave_fd = pty.openpty()
            proc = subprocess.Popen(
                command,
                cwd=str(self.base_dir),
                env=build_wine_env(),
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
            )
            os.close(slave_fd)
            self._service_pty_fds[name] = master_fd
            threading.Thread(
                target=self._drain_pty,
                args=(master_fd, log_path),
                daemon=True,
            ).start()
            return proc

        return subprocess.Popen(
            [str(exe_path), '--config', str(config_path)],
            creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == 'win32' else 0
        )

    def start_master(self, config_path):
        """启动 Master 服务"""
        if (self.master_running and self._check_process_alive(self.master_process)) or self._find_service_processes("MT5_Master"):
            return {'success': False, 'error': 'Master 已在运行'}
        
        try:
            # 查找 Master exe
            master_exe = self._find_executable("MT5_Master")
            if not master_exe:
                if sys.platform == 'darwin':
                    return {'success': False, 'error': '未找到 MT5_Master.exe（macOS 通过 Wine 运行 Windows 版服务，请确认安装目录中包含该文件）'}
                return {'success': False, 'error': '找不到 Master 可执行文件 (尝试过: MT5_Master.exe, MT5_Master_Panel.exe)'}
            
            self.master_process = self._launch_service(
                master_exe, Path(config_path), 'master'
            )
            
            self.master_running = True
            return {'success': True, 'pid': self.master_process.pid}
            
        except Exception as e:
            self.master_running = False
            return {'success': False, 'error': str(e)}
    
    def stop_master(self):
        """停止 Master 服务"""
        if not self.master_running:
            return {'success': False, 'error': 'Master 未在运行'}
        
        try:
            if self.master_process and self.master_process.pid:
                # 使用进程树终止（包括所有子进程）
                self._kill_process_tree(self.master_process.pid)
            self._kill_service_processes("MT5_Master")
            
            self.master_running = False
            self.master_process = None
            return {'success': True}
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def start_slave(self, config_path):
        """启动 Slave 服务"""
        if (self.slave_running and self._check_process_alive(self.slave_process)) or self._find_service_processes("MT5_Slave"):
            return {'success': False, 'error': 'Slave 已在运行'}
        
        try:
            # 查找 Slave exe
            slave_exe = self._find_executable("MT5_Slave")
            if not slave_exe:
                if sys.platform == 'darwin':
                    return {'success': False, 'error': '未找到 MT5_Slave.exe（macOS 通过 Wine 运行 Windows 版服务，请确认安装目录中包含该文件）'}
                return {'success': False, 'error': '找不到 Slave 可执行文件 (尝试过: MT5_Slave.exe, MT5_Slave_Panel.exe)'}
            
            self.slave_process = self._launch_service(
                slave_exe, Path(config_path), 'slave'
            )
            
            self.slave_running = True
            return {'success': True, 'pid': self.slave_process.pid}
            
        except Exception as e:
            self.slave_running = False
            return {'success': False, 'error': str(e)}
    
    def stop_slave(self):
        """停止 Slave 服务"""
        if not self.slave_running:
            return {'success': False, 'error': 'Slave 未在运行'}
        
        try:
            if self.slave_process and self.slave_process.pid:
                # 使用进程树终止（包括所有子进程）
                self._kill_process_tree(self.slave_process.pid)
            self._kill_service_processes("MT5_Slave")
            
            self.slave_running = False
            self.slave_process = None
            return {'success': True}
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def check_all_processes(self):
        """
        检查所有进程的真实状态
        优先使用心跳文件检测，其次使用 poll() 检测
        """
        import time
        
        # 检查 Master 进程
        master_alive = False
        service_procs = self._find_service_processes("MT5_Master")
        if service_procs:
            master_alive = True
            self.master_running = True
        elif self.master_process:
            # 方法1: 检查进程是否存活
            if self._check_process_alive(self.master_process):
                master_alive = True
            else:
                self.master_running = False
                self.master_process = None
        
        # 方法2: 检查心跳文件（更可靠）
        master_heartbeat = self.base_dir / 'logs' / 'master.heartbeat'
        if master_heartbeat.exists():
            try:
                with open(master_heartbeat, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
                    if lines:
                        last_heartbeat_time = float(lines[0].strip())
                        current_time = time.time()
                        # 如果心跳文件在 60 秒内更新过，认为进程存活
                        if current_time - last_heartbeat_time < 60:
                            master_alive = True
                            self.master_running = True
                        else:
                            # 心跳超时，进程可能卡死
                            self.master_running = False
                            self.master_process = None
            except Exception:
                pass
        
        if not master_alive:
            self.master_running = False
        
        # 检查 Slave 进程
        slave_alive = False
        service_procs = self._find_service_processes("MT5_Slave")
        if service_procs:
            slave_alive = True
            self.slave_running = True
        elif self.slave_process:
            # 方法1: 检查进程是否存活
            if self._check_process_alive(self.slave_process):
                slave_alive = True
            else:
                self.slave_running = False
                self.slave_process = None
        
        # 方法2: 检查心跳文件（更可靠）
        slave_heartbeat = self.base_dir / 'logs' / 'slave.heartbeat'
        if slave_heartbeat.exists():
            try:
                with open(slave_heartbeat, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
                    if lines:
                        last_heartbeat_time = float(lines[0].strip())
                        current_time = time.time()
                        # 如果心跳文件在 60 秒内更新过，认为进程存活
                        if current_time - last_heartbeat_time < 60:
                            slave_alive = True
                            self.slave_running = True
                        else:
                            # 心跳超时，进程可能卡死
                            self.slave_running = False
                            self.slave_process = None
            except Exception:
                pass
        
        if not slave_alive:
            self.slave_running = False
    
    def _find_executable(self, name):
        """查找可执行文件"""
        possible_names = [
            f"{name}_Panel.exe",     # 旧版 Windows 打包名称
            f"{name}.exe",           # GitHub Actions 打包名称
            name,
            f"{name}.app/Contents/MacOS/{name}",
            f"{name}_Panel.app/Contents/MacOS/{name}_Panel",
        ]
        
        for exe_name in possible_names:
            exe_path = self.base_dir / exe_name
            if exe_path.exists():
                return exe_path
        
        return None