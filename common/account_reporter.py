"""
账户状态上报器（内部使用，用户无感知）

功能：
- 定期上报账户状态到收费系统
- 检测账户有效性（可选）
- 静默运行，不影响主业务流程
"""

import threading
import time
from typing import Optional, Callable

try:
    import requests
except ImportError:
    requests = None

from common.mt5_runtime import get_mt5_module
from common.utils import setup_logger

mt5 = get_mt5_module()


class AccountReporter:
    """
    账户状态上报器
    
    定期上报账户状态，可选检查账户有效性
    """
    
    def __init__(
        self,
        proxy_url: str = "https://trademind.work/auth-proxy",
        interval: int = 60,
        mt5_account_id: Optional[int] = None,
        on_account_disabled: Optional[Callable] = None
    ):
        """
        初始化上报器
        
        Args:
            proxy_url: Auth Proxy 地址
            interval: 上报间隔（秒）
            mt5_account_id: MT5 账号 ID
            on_account_disabled: 账户被禁用时的回调函数（可选）
        """
        self.proxy_url = proxy_url.rstrip('/')
        self.interval = interval
        self.mt5_account_id = mt5_account_id
        self.on_account_disabled = on_account_disabled
        self.running = False
        self.thread: Optional[threading.Thread] = None
        self.logger = setup_logger("account_reporter", "logs/reporter.log")
        
    def start(self, mt5_account_id: Optional[int] = None):
        """
        启动上报器（后台线程）
        
        Args:
            mt5_account_id: MT5 账号 ID（如果未在初始化时提供）
        """
        if mt5_account_id:
            self.mt5_account_id = mt5_account_id
        
        if not self.mt5_account_id:
            self.logger.warning("Cannot start reporter: no account ID")
            return
        
        if self.running:
            return
        
        self.running = True
        self.thread = threading.Thread(target=self._report_loop, daemon=True)
        self.thread.start()
        self.logger.info(f"Account reporter started for {self.mt5_account_id} (interval: {self.interval}s)")
        
    def stop(self):
        """停止上报器"""
        self.running = False
        if self.thread:
            self.thread.join(timeout=5)
        self.logger.info("Account reporter stopped")
        
    def _report_loop(self):
        """上报循环（后台运行）"""
        while self.running:
            try:
                should_continue = self._report_once()
                
                # 如果检测到账户被禁用，退出循环
                if not should_continue:
                    self.logger.warning(f"Account {self.mt5_account_id} disabled, stopping reporter")
                    break
                    
            except Exception as e:
                # 静默处理错误，不中断循环
                self.logger.debug(f"Report error (will retry): {e}")
            
            # 等待下一个周期
            time.sleep(self.interval)
    
    def _report_once(self) -> bool:
        """
        执行一次上报
        
        Returns:
            bool: 是否继续运行（False 表示账户被禁用）
        """
        try:
            if requests is None:
                self.logger.debug("requests not installed, skip report")
                return True
            if mt5 is None:
                self.logger.debug("MetaTrader5 module not available, skip report")
                return True

            # 确保 MT5 连接
            if not mt5.initialize():
                self.logger.debug("MT5 not available, skip report")
                return True
            
            # 获取账户信息
            account_info = mt5.account_info()
            if not account_info:
                self.logger.debug("No account info, skip report")
                return True
            
            # 获取当前持仓信息
            positions = mt5.positions_get()
            position_count = len(positions) if positions else 0
            
            # 构建持仓摘要
            position_details = []
            if positions:
                for pos in positions:
                    position_details.append({
                        "symbol": pos.symbol,
                        "type": "BUY" if pos.type == 0 else "SELL",
                        "volume": pos.volume,
                        "price_open": pos.price_open,
                        "price_current": pos.price_current,
                        "profit": pos.profit,
                        "swap": pos.swap,
                        "magic": pos.magic
                    })
            
            # 构建上报数据（完整信息）
            payload = {
                "account": self.mt5_account_id,
                "server": account_info.server,              # 服务器
                "company": account_info.company,            # 券商
                "balance": account_info.balance,            # 余额
                "equity": account_info.equity,              # 净值
                "margin": account_info.margin,              # 占用保证金
                "marginFree": account_info.margin_free,     # 可用保证金
                "marginLevel": account_info.margin_level,   # 保证金比例
                "asset": account_info.equity,               # 总资产（净值=总资产）
                "profit": account_info.profit,              # 浮动盈亏
                "swap": account_info.swap,                  # 累计掉期
                "positionCount": position_count,            # 当前持仓数量
                "positions": position_details,              # 持仓详情列表
                "symbol": "",
                "ea": "TradeMind-Follow-System-trademind-follow"
            }
            
            # 发送到 Auth Proxy
            response = requests.post(
                f"{self.proxy_url}/api/report",
                json=payload,
                timeout=3
            )
            
            if response.status_code == 200:
                result = response.json()
                
                # 检查账户状态（如果 Auth Proxy 返回了状态）
                if not result.get('ok', True):
                    reason = result.get('reason', 'Unknown')
                    self.logger.warning(f"Account {self.mt5_account_id} disabled: {reason}")
                    
                    # 触发断开回调
                    if self.on_account_disabled:
                        self.logger.info(f"Triggering disconnect callback for account {self.mt5_account_id}")
                        self.on_account_disabled(reason)
                    
                    return False  # 停止上报
                
                self.logger.debug(
                    f"Reported account {self.mt5_account_id}: "
                    f"balance=${account_info.balance:.2f}, "
                    f"equity=${account_info.equity:.2f}, "
                    f"positions={position_count}"
                )
                return True
            else:
                self.logger.debug(f"Report failed: HTTP {response.status_code}")
                return True
                
        except requests.exceptions.RequestException as e:
            self.logger.debug(f"Network error: {e}")
            return True  # 网络错误不停止
        except Exception as e:
            self.logger.debug(f"Unexpected error: {e}")
            return True


if __name__ == "__main__":
    # 测试代码
    def on_disabled(reason):
        print(f"⚠️  Account disabled: {reason}")
        print("Disconnecting...")
    
    reporter = AccountReporter(
        interval=10,
        on_account_disabled=on_disabled
    )
    reporter.start(mt5_account_id=123456)
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        reporter.stop()
        print("\nStopped")