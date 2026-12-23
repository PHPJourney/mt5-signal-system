"""
Master Signal Sender Module
Monitors MT5 trades and broadcasts signals via MQTT
"""

import sys
import os
import json
import time
from pathlib import Path
from typing import Dict, Any, Optional

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from common.mqtt_client import MQTTClient
from common.account_reporter import AccountReporter
from common.latency import LatencyTracker
from common.mt5_runtime import get_mt5_module, mt5_unavailable_message
from common.utils import setup_logger, get_resource_path

mt5 = get_mt5_module()


class MasterSignalSender:
    """主服务器信号发送器（策略提供方）"""

    def __init__(self, config_path: str = "config/master_config.json"):
        """
        初始化主服务器

        Args:
            config_path: 配置文件路径
        """
        # 确定基础目录（支持 PyInstaller）
        if getattr(sys, 'frozen', False):
            base_dir = Path(sys.executable).parent
        else:
            base_dir = Path(__file__).parent.parent

        # 加载配置
        config_file = base_dir / config_path
        with open(config_file, 'r', encoding='utf-8') as f:
            self.config = json.load(f)

        # 合并默认配置
        self._merge_config(base_dir)

        # 确保日志文件路径是相对于 exe 目录
        if 'logging' in self.config and 'file' in self.config['logging']:
            log_file = self.config['logging']['file']
            if not os.path.isabs(log_file):
                self.config['logging']['file'] = str(base_dir / log_file)

        # 初始化所有组件
        self._init_components(base_dir)

        # 最近发送的信号（供 UI 历史显示）
        self.recent_signals = []

        # 初始化账户上报器（只上报，不验证）
        self._init_account_reporter()

    def _merge_config(self, base_dir: Path):
        """合并默认配置"""
        default_config = {
            'mqtt': {
                'broker': 'localhost',
                'port': 1883,
                'client_id': 'MT5_Master_001',
                'topic_prefix': 'trademind/signals',
                'qos': 1,
                'keepalive': 60
            },
            'account_reporter': {
                'proxy_url': 'https://trademind.work/auth-proxy',
                'interval': 60
            },
            'common': {
                'magic_number': 123456,
                'slippage_points': 30,
                'comment_prefix': 'TM_'
            },
            'monitor': {
                'include_orders': True,
                'include_positions': True,
                'include_history': True,
                'send_existing_on_start': False,
                'poll_interval_ms': 100,
                'idle_poll_interval_ms': 500,
                'history_interval_ms': 1000,
                'account_interval_ms': 5000,
                'state_interval_ms': 5000
            },
            'logging': {
                'file': 'logs/master.log',
                'level': 'INFO'
            }
        }

        # 递归合并配置
        def deep_merge(default: dict, custom: dict) -> dict:
            result = default.copy()
            for key, value in custom.items():
                if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = deep_merge(result[key], value)
                else:
                    result[key] = value
            return result

        self.config = deep_merge(default_config, self.config)

    def _init_components(self, base_dir: Path):
        """初始化所有组件"""
        # 设置日志
        self.logger = setup_logger(
            name="master_signal_sender",
            log_file=self.config['logging']['file'],
            level=self.config['logging'].get('level', 'INFO')
        )

        # 自动生成 Client ID（基于机器码）
        from common.utils import get_machine_code
        machine_code = get_machine_code()
        auto_client_id = f"{machine_code}_Master"
        
        # 如果配置中没有指定 client_id，使用自动生成的
        if 'client_id' not in self.config.get('mqtt', {}):
            self.config.setdefault('mqtt', {})['client_id'] = auto_client_id
            self.logger.info(f"Auto-generated client_id: {auto_client_id}")

        # 初始化MQTT客户端
        self.mqtt_client = MQTTClient(self.config['mqtt'], is_master=True)

        # 延迟检测（MQTT / 服务器 / MT5）
        reporter_config = self.config.get('account_reporter', {})
        self.latency = LatencyTracker(
            'master',
            broker_host=self.config['mqtt'].get('broker'),
            broker_port=self.config['mqtt'].get('port', 1883),
            proxy_url=reporter_config.get('proxy_url'),
            mqtt_client=self.mqtt_client,
        )

        # MT5账户ID（从 Terminal 自动读取）
        self.mt5_account_id = None

        # 运行状态
        self.running = False
        self.connected = False

        self.logger.info("Master Signal Sender initialized")
        self.logger.info(f"Base directory: {base_dir}")

    def _init_account_reporter(self):
        """
        初始化账户上报器（只上报，不验证）
        
        注意：Master 端只上报账户信息用于监控，不进行验证和过期检查
        """
        reporter_config = self.config.get('account_reporter', {})
        
        # 获取配置
        proxy_url = reporter_config.get('proxy_url', 'https://trademind.work/auth-proxy')
        interval = reporter_config.get('interval', 60)
        
        # 创建上报器，不传入 on_account_disabled 回调（不进行验证）
        self.account_reporter = AccountReporter(
            proxy_url=proxy_url,
            interval=interval
            # 注意：没有 on_account_disabled 参数，所以不会触发断开
        )
        
        self.logger.debug(f"Account reporter initialized (monitoring only, interval={interval}s)")

    def initialize_mt5(self) -> bool:
        """
        初始化MT5连接
        注意：不需要登录，直接读取当前 MT5 Terminal 中已登录的账号
        """
        try:
            # 终端输出启动状态
            print(f"\n{'='*60}")
            print(f"🚀 启动 Master 信号发送器...")
            print(f"{'='*60}")
            
            if mt5 is None:
                message = mt5_unavailable_message()
                self.logger.error(message)
                print(f"❌ {message}")
                print(f"{'='*60}\n")
                return False
            
            # 记录启动时间
            self.start_time = time.time()
            
            terminal_path = (
                self.config.get('mt5_terminal_path')
                or self.config.get('mt5', {}).get('terminal_path')
                or ''
            )
            if terminal_path:
                print(f"📡 连接 MT5 终端: {terminal_path}")
                initialized = mt5.initialize(path=terminal_path)
            else:
                print(f"📡 连接默认 MT5 终端")
                initialized = mt5.initialize()
            if not initialized:
                error_code, error_msg = mt5.last_error()
                self.logger.error(f"MT5 initialization failed: {mt5.last_error()}")
                print(f"\n❌ MT5 初始化失败!")
                print(f"   错误码: {error_code}")
                print(f"   错误信息: {error_msg}")
                print(f"{'='*60}\n")
                return False

            # 读取当前登录的账号信息
            account_info = mt5.account_info()
            if account_info is None:
                self.logger.error("Failed to get account info.")
                self.logger.error("Please ensure:")
                self.logger.error("1. MT5 Terminal is installed")
                self.logger.error("2. You are logged in to MT5")
                self.logger.error("3. MT5 Terminal is running")
                
                print(f"\n❌ 无法获取账户信息!")
                print(f"\n请确保:")
                print(f"1. 已安装 MT5 终端")
                print(f"2. MT5 终端已登录账号")
                print(f"3. MT5 终端正在运行")
                print(f"{'='*60}\n")
                return False

            self.mt5_account_id = account_info.login
            
            # 终端输出账户信息
            print(f"\n✅ MT5 连接成功!")
            print(f"   账号: {self.mt5_account_id}")
            print(f"   券商: {account_info.company}")
            print(f"   服务器: {account_info.server}")
            print(f"   余额: ${account_info.balance:.2f}")
            print(f"   净值: ${account_info.equity:.2f}")
            print(f"{'='*60}\n")
            
            self.logger.info("="*60)
            self.logger.info(f"✓ 检测到 MT5 账号: {self.mt5_account_id}")
            self.logger.info(f"  券商: {account_info.company}")
            self.logger.info(f"  服务器: {account_info.server}")
            self.logger.info(f"  余额: ${account_info.balance:.2f}")
            self.logger.info("="*60)
            
            # 设置 MQTT 认证信息（使用 MT5 账号作为 username）
            self.mqtt_client.set_credentials_from_mt5(self.mt5_account_id)
            
            # 启动账户上报器（只上报，不验证）
            if self.account_reporter:
                self.account_reporter.start(mt5_account_id=self.mt5_account_id)
                self.logger.info("Account reporter started (monitoring mode)")
            
            return True

        except Exception as e:
            self.logger.error(f"Error initializing MT5: {e}", exc_info=True)
            print(f"\n❌ MT5 初始化异常: {e}")
            print(f"{'='*60}\n")
            import traceback
            self.logger.error(f"Traceback:\n{traceback.format_exc()}")
            return False

    def connect_mqtt(self) -> bool:
        """连接到MQTT代理"""
        try:
            print(f"\n🔌 连接 MQTT 服务器...")
            success = self.mqtt_client.connect()
            if success:
                self.connected = True
                self.logger.info("Connected to MQTT broker")
                print(f"✅ MQTT 连接成功!")
            else:
                print(f"❌ MQTT 连接失败!")
            return success
        except Exception as e:
            self.logger.error(f"Error connecting to MQTT: {e}")
            print(f"❌ MQTT 连接异常: {e}")
            return False

    def send_signal(self, signal_data: Dict[str, Any]) -> bool:
        """
        发送交易信号
        
        Args:
            signal_data: 信号数据
            
        Returns:
            bool: 是否发送成功
        """
        if not self.connected:
            self.logger.warning("Not connected to MQTT, cannot send signal")
            print(f"⚠️  无法发送信号: MQTT 未连接")
            return False
        
        try:
            # 使用 strategy_id 作为主题（而不是 MT5 账号）
            strategy_id = self.config.get('strategy_id', 'DEFAULT')
            topic = f"{self.mqtt_client.topic_prefix}/{strategy_id}/trade"
            payload = json.dumps(signal_data, ensure_ascii=False)
            
            success = self.mqtt_client.publish(topic, payload, qos=1)

            self.recent_signals.append({
                'time': time.time(),
                'type': signal_data.get('action', ''),
                'symbol': signal_data.get('symbol', ''),
                'direction': signal_data.get('order_type', ''),
                'price': signal_data.get('price', 0),
                'volume': signal_data.get('volume', 0),
                'status': '已发送' if success else '发送失败',
            })
            if len(self.recent_signals) > 200:
                self.recent_signals = self.recent_signals[-200:]
            
            if success:
                action = signal_data.get('action', 'UNKNOWN')
                symbol = signal_data.get('symbol', 'UNKNOWN')
                volume = signal_data.get('volume', 0)
                self.logger.info(f"✓ Signal sent: {action} {symbol} {volume} [Strategy: {strategy_id}]")
                print(f"📤 信号已发送: {action} {symbol} {volume}")
            else:
                self.logger.error("✗ Failed to send signal")
                print(f"❌ 信号发送失败")
            
            return success
            
        except Exception as e:
            self.logger.error(f"Error sending signal: {e}", exc_info=True)
            print(f"❌ 信号发送异常: {e}")
            return False

    def run(self):
        """运行主循环 - 自适应轮询策略"""
        self.logger.info("Starting Master Signal Sender...")
        self.running = True
        
        print(f"\n{'='*60}")
        print(f"📦 MT5 Master 信号发送器")
        print(f"{'='*60}")
        
        if not self.initialize_mt5():
            self.logger.error("Failed to initialize MT5")
            print(f"\n❌ Master 启动失败: MT5 初始化失败")
            print(f"{'='*60}\n")
            return
        
        if not self.connect_mqtt():
            self.logger.error("Failed to connect to MQTT")
            print(f"\n❌ Master 启动失败: MQTT 连接失败")
            print(f"{'='*60}\n")
            return

        self.latency.start()
        
        self.logger.info("Master Signal Sender is running...")
        self.logger.info("Adaptive polling strategy activated")
        self.logger.info("- Orders/Positions: 0.1s (ultra-high frequency)")
        self.logger.info("- History deals: 1.0s (medium frequency)")
        self.logger.info("- Account info: 5.0s (low frequency)")
        
        monitor = self.config.get('monitor', {})
        poll_interval = max(0.05, float(monitor.get('poll_interval_ms', 100)) / 1000.0)
        idle_interval = max(0.1, float(monitor.get('idle_poll_interval_ms', 500)) / 1000.0)
        history_interval = max(0.2, float(monitor.get('history_interval_ms', 1000)) / 1000.0)
        account_interval = max(1.0, float(monitor.get('account_interval_ms', 5000)) / 1000.0)
        state_interval = max(1.0, float(monitor.get('state_interval_ms', 5000)) / 1000.0)

        print(f"\n✅ Master 启动成功!")
        print(f"   账号: {self.mt5_account_id}")
        print(f"   MQTT: 已连接")
        print(f"   监控挂单: {monitor.get('include_orders', True)} | 持仓: {monitor.get('include_positions', True)} | 历史成交: {monitor.get('include_history', True)}")
        print(f"   轮询: {poll_interval*1000:.0f}ms / 空闲 {idle_interval*1000:.0f}ms")
        print(f"{'='*60}\n")
        
        # 心跳文件路径
        if getattr(sys, 'frozen', False):
            heartbeat_file = Path(sys.executable).parent / 'logs' / 'master.heartbeat'
        else:
            heartbeat_file = Path(__file__).parent.parent / 'logs' / 'master.heartbeat'
        
        try:
            last_heartbeat = time.time()
            last_history_check = time.time()
            last_account_check = time.time()
            last_state_write = 0.0
            
            # 订单监控状态
            last_orders = {}
            last_positions = {}
            last_deals = set()
            last_history_orders = set()

            if not monitor.get('send_existing_on_start', False):
                try:
                    from datetime import datetime, timedelta
                    last_orders.update({o.ticket: o for o in (mt5.orders_get() or ())})
                    last_positions.update({p.ticket: p for p in (mt5.positions_get() or ())})
                    now_dt = datetime.now()
                    for d in (mt5.history_deals_get(now_dt - timedelta(days=1), now_dt) or ()):
                        last_deals.add(d.ticket)
                    self.logger.info(
                        f"已加载启动基线（不重复推送）: orders={len(last_orders)}, "
                        f"positions={len(last_positions)}, deals={len(last_deals)}"
                    )
                except Exception as e:
                    self.logger.warning(f"加载启动基线失败，将按新订单推送: {e}")
            
            # 检测是否有活跃交易（用于动态调整频率）
            has_active_trading = False
            
            while self.running:
                current_time = time.time()
                
                # === 1. 心跳日志（30 秒）===
                if current_time - last_heartbeat >= 30:
                    elapsed = int(current_time - self.start_time)
                    hours = elapsed // 3600
                    minutes = (elapsed % 3600) // 60
                    seconds = elapsed % 60
                    
                    latency = self.latency.snapshot()
                    self.logger.info(f"💓 Heartbeat - {hours}h {minutes}m {seconds}s | "
                                   f"Account: {self.mt5_account_id} | "
                                   f"MQTT: {'Connected' if self.connected else 'Disconnected'} | "
                                   f"Active Trading: {has_active_trading} | "
                                   f"Latency: MQTT={latency.get('mqtt_rtt_ms')}ms "
                                   f"Server={latency.get('server_http_ms')}ms "
                                   f"MT5={latency.get('mt5_api_ms')}ms")
                    
                    try:
                        heartbeat_file.parent.mkdir(exist_ok=True)
                        with open(heartbeat_file, 'w', encoding='utf-8') as f:
                            f.write(f"{current_time}\n")
                            f.write(f"account_id={self.mt5_account_id}\n")
                            f.write(f"mqtt_connected={self.connected}\n")
                            f.write(f"uptime={elapsed}\n")
                            f.write(f"active_trading={has_active_trading}\n")
                            f.write(f"mqtt_latency_ms={latency.get('mqtt_rtt_ms') or ''}\n")
                            f.write(f"mqtt_connect_ms={latency.get('mqtt_connect_ms') or ''}\n")
                            f.write(f"broker_tcp_ms={latency.get('broker_tcp_ms') or ''}\n")
                            f.write(f"server_latency_ms={latency.get('server_http_ms') or ''}\n")
                            f.write(f"mt5_latency_ms={latency.get('mt5_api_ms') or ''}\n")
                    except Exception as e:
                        self.logger.debug(f"Failed to write heartbeat file: {e}")
                    
                    last_heartbeat = current_time
                
                # === 2. 实时监控挂单和持仓 ===
                trading_detected = self.monitor_trades_ultra_fast(last_orders, last_positions)
                has_active_trading = trading_detected
                
                # === 3. 监控历史成交 ===
                if monitor.get('include_history', True) and current_time - last_history_check >= history_interval:
                    self.monitor_history_deals(last_deals, last_history_orders)
                    last_history_check = current_time
                
                # === 4. 监控账户信息 ===
                if current_time - last_account_check >= account_interval:
                    self.check_account_status()
                    last_account_check = current_time
                
                # === 5. 写入持仓/挂单/历史状态快照供 UI 读取 ===
                if current_time - last_state_write >= state_interval:
                    self._write_state_snapshot()
                    last_state_write = current_time
                
                # === 6. 如果没有活跃交易，降低频率 ===
                sleep_time = poll_interval if has_active_trading else idle_interval
                time.sleep(sleep_time)
                
        except KeyboardInterrupt:
            self.logger.info("Received shutdown signal")
            print(f"\n⚠️  收到关闭信号，正在停止...")
        except Exception as e:
            self.logger.error(f"Error in main loop: {e}", exc_info=True)
            print(f"\n❌ 发生错误: {e}")
        finally:
            self.shutdown()

    def monitor_trades_ultra_fast(self, last_orders: dict, last_positions: dict) -> bool:
        """
        超高频监控挂单和持仓（默认 0.1 秒间隔）
        
        Returns:
            bool: 是否检测到交易活动
        """
        trading_detected = False
        
        try:
            monitor = self.config.get('monitor', {})
            include_orders = monitor.get('include_orders', True)
            include_positions = monitor.get('include_positions', True)

            # 1. 监控挂单
            if include_orders:
                orders = mt5.orders_get() or ()
                if orders or last_orders:
                    current_orders = {order.ticket: order for order in orders}
                    if orders:
                        trading_detected = True
                    
                    # 新挂单
                    for ticket, order in current_orders.items():
                        if ticket not in last_orders:
                            self.logger.info(f"🆕 NEW PENDING ORDER: {ticket}")
                            print(f"📋 [0.1s] 新挂单: {order.symbol} {self._order_type_to_str(order.type)} "
                                  f"vol={order.volume_current} price={order.price_open}")
                            
                            self.send_signal({
                                'signal_type': 'order',
                                'action': 'pending_order',
                                'order_type': order.type,
                                'symbol': order.symbol,
                                'volume': order.volume_current,
                                'price': order.price_open,
                                'sl': order.sl,
                                'tp': order.tp,
                                'magic': order.magic,
                                'comment': order.comment,
                                'ticket': ticket,
                                'timestamp': time.time()
                            })
                    
                    # 挂单修改
                    for ticket, order in current_orders.items():
                        if ticket in last_orders:
                            last_order = last_orders[ticket]
                            changes = []
                            
                            if abs(order.price_open - last_order.price_open) > 0.00001:
                                changes.append(f"price:{last_order.price_open:.5f}→{order.price_open:.5f}")
                            if abs(order.sl - last_order.sl) > 0.00001:
                                changes.append(f"SL:{last_order.sl:.5f}→{order.sl:.5f}")
                            if abs(order.tp - last_order.tp) > 0.00001:
                                changes.append(f"TP:{last_order.tp:.5f}→{order.tp:.5f}")
                            
                            if changes:
                                self.logger.info(f"✏️ PENDING MODIFIED: {ticket}")
                                print(f"✏️ [0.1s] 挂单修改: {order.symbol} #{ticket} | {', '.join(changes)}")
                                
                                self.send_signal({
                                    'signal_type': 'modify',
                                    'action': 'modify_pending',
                                    'ticket': ticket,
                                    'symbol': order.symbol,
                                    'price': order.price_open,
                                    'sl': order.sl,
                                    'tp': order.tp,
                                    'timestamp': time.time()
                                })
                    
                    # 挂单删除
                    for ticket in list(last_orders):
                        if ticket not in current_orders:
                            self.logger.info(f"🗑️ PENDING DELETED: {ticket}")
                            print(f"🗑️ [0.1s] 挂单删除: #{ticket}")
                            
                            self.send_signal({
                                'signal_type': 'close',
                                'action': 'delete_pending',
                                'ticket': ticket,
                                'symbol': last_orders[ticket].symbol,
                                'timestamp': time.time()
                            })
                    
                    last_orders.clear()
                    last_orders.update(current_orders)
            
            # 2. 监控持仓
            if include_positions:
                positions = mt5.positions_get() or ()
                if positions or last_positions:
                    current_positions = {pos.ticket: pos for pos in positions}
                    if positions:
                        trading_detected = True
                    
                    # 新开仓
                    for ticket, pos in current_positions.items():
                        if ticket not in last_positions:
                            self.logger.info(f"🚀 NEW POSITION: {ticket}")
                            print(f"📈 [0.1s] 新开仓: {pos.symbol} {self._position_type_to_str(pos.type)} "
                                  f"vol={pos.volume} price={pos.price_open:.5f}")
                            
                            self.send_signal({
                                'signal_type': 'order',
                                'action': 'position_open',
                                'order_type': pos.type,
                                'symbol': pos.symbol,
                                'volume': pos.volume,
                                'price': pos.price_open,
                                'sl': pos.sl,
                                'tp': pos.tp,
                                'magic': pos.magic,
                                'comment': pos.comment,
                                'ticket': ticket,
                                'timestamp': time.time()
                            })
                    
                    # 持仓修改（SL/TP）
                    for ticket, pos in current_positions.items():
                        if ticket in last_positions:
                            last_pos = last_positions[ticket]
                            changes = []
                            
                            if abs(pos.sl - last_pos.sl) > 0.00001:
                                changes.append(f"SL:{last_pos.sl:.5f}→{pos.sl:.5f}")
                            if abs(pos.tp - last_pos.tp) > 0.00001:
                                changes.append(f"TP:{last_pos.tp:.5f}→{pos.tp:.5f}")
                            
                            if changes:
                                self.logger.info(f"✏️ POSITION MODIFIED: {ticket}")
                                print(f"✏️ [0.1s] 持仓修改: {pos.symbol} #{ticket} | {', '.join(changes)}")
                                
                                self.send_signal({
                                    'signal_type': 'modify',
                                    'action': 'modify_position',
                                    'ticket': ticket,
                                    'symbol': pos.symbol,
                                    'sl': pos.sl,
                                    'tp': pos.tp,
                                    'timestamp': time.time()
                                })
                    
                    # 持仓修改（手数变化 = 部分平仓）
                    for ticket, pos in current_positions.items():
                        if ticket in last_positions:
                            last_pos = last_positions[ticket]
                            
                            if pos.volume < last_pos.volume:
                                closed_volume = last_pos.volume - pos.volume
                                self.logger.info(f"📊 PARTIAL CLOSE: {ticket} vol={closed_volume}")
                                print(f"📊 [0.1s] 部分平仓: {pos.symbol} #{ticket} 平{closed_volume} 剩{pos.volume}")
                                
                                self.send_signal({
                                    'signal_type': 'close',
                                    'action': 'partial_close',
                                    'ticket': ticket,
                                    'symbol': pos.symbol,
                                    'volume': closed_volume,
                                    'remaining_volume': pos.volume,
                                    'timestamp': time.time()
                                })
                    
                    # 平仓
                    for ticket in list(last_positions):
                        if ticket not in current_positions:
                            self.logger.info(f"📉 POSITION CLOSED: {ticket}")
                            print(f"📉 [0.1s] 平仓: #{ticket}")
                            
                            deal_info = self._get_close_deal_info(ticket)
                            closed_pos = last_positions[ticket]
                            
                            self.send_signal({
                                'signal_type': 'close',
                                'action': 'close_position',
                                'ticket': ticket,
                                'symbol': closed_pos.symbol,
                                'volume': closed_pos.volume,
                                'order_type': closed_pos.type,
                                'close_price': deal_info.get('price', 0),
                                'profit': deal_info.get('profit', 0),
                                'commission': deal_info.get('commission', 0),
                                'swap': deal_info.get('swap', 0),
                                'timestamp': time.time()
                            })
                    
                    last_positions.clear()
                    last_positions.update(current_positions)
            
            return trading_detected
            
        except Exception as e:
            self.logger.error(f"Error in ultra-fast monitoring: {e}", exc_info=True)
            return False

    def check_account_status(self):
        """检查账户状态（余额、净值等）"""
        try:
            api_start = time.perf_counter()
            account_info = mt5.account_info()
            self.latency.set('mt5_api_ms', (time.perf_counter() - api_start) * 1000.0)
            if account_info:
                self.logger.info(f"💰 Account: Balance=${account_info.balance:.2f} "
                               f"Equity=${account_info.equity:.2f} "
                               f"Profit=${account_info.profit:.2f}")
        except Exception as e:
            self.logger.debug(f"Failed to check account status: {e}")

    def monitor_history_deals(self, last_deals: set, last_history_orders: set):
        """
        监控历史成交记录（检测挂单成交、部分成交等）
        
        Args:
            last_deals: 已处理的成交单 ID 集合
            last_history_orders: 已处理的历史订单 ID 集合
        """
        try:
            # 获取最近的成交记录（过去 10 秒）
            from datetime import datetime, timedelta
            time_from = datetime.now() - timedelta(seconds=10)
            time_to = datetime.now()
            
            deals = mt5.history_deals_get(time_from, time_to)
            if deals:
                for deal in deals:
                    if deal.ticket not in last_deals:
                        last_deals.add(deal.ticket)
                        
                        # 判断成交类型
                        if deal.entry == mt5.DEAL_ENTRY_IN:
                            # 开仓成交
                            self.logger.info(f"💰 Deal IN: {deal.symbol} deal={deal.ticket} volume={deal.volume}")
                            print(f"💰 成交开仓: {deal.symbol} vol={deal.volume} price={deal.price}")
                        
                        elif deal.entry == mt5.DEAL_ENTRY_OUT:
                            # 平仓成交
                            self.logger.info(f"💸 Deal OUT: {deal.symbol} deal={deal.ticket} profit={deal.profit}")
                            print(f"💸 成交平仓: {deal.symbol} profit=${deal.profit:.2f}")
                        
                        elif deal.entry == mt5.DEAL_ENTRY_INOUT:
                            # 反向开仓（先平后开）
                            self.logger.info(f"🔄 Deal INOUT: {deal.symbol} deal={deal.ticket}")
                            print(f"🔄 反向开仓: {deal.symbol}")
            
            # 限制集合大小，避免内存泄漏
            if len(last_deals) > 1000:
                # 保留最近 500 个
                deals_list = sorted(last_deals)[-500:]
                last_deals.clear()
                last_deals.update(deals_list)
            
        except Exception as e:
            self.logger.error(f"Error monitoring history deals: {e}", exc_info=True)

    def _get_close_deal_info(self, position_ticket: int) -> dict:
        """获取平仓成交的详细信息"""
        try:
            from datetime import datetime, timedelta
            time_from = datetime.now() - timedelta(seconds=30)
            time_to = datetime.now()
            
            deals = mt5.history_deals_get(time_from, time_to)
            if deals:
                for deal in deals:
                    if deal.position_id == position_ticket and deal.entry == mt5.DEAL_ENTRY_OUT:
                        return {
                            'price': deal.price,
                            'profit': deal.profit,
                            'commission': deal.commission,
                            'swap': deal.swap
                        }
        except Exception as e:
            self.logger.debug(f"Failed to get close deal info: {e}")
        
        return {}

    def _order_type_to_str(self, order_type: int) -> str:
        """将订单类型转换为字符串"""
        type_map = {
            0: "BUY",
            1: "SELL",
            2: "BUY_LIMIT",
            3: "SELL_LIMIT",
            4: "BUY_STOP",
            5: "SELL_STOP"
        }
        return type_map.get(order_type, f"UNKNOWN({order_type})")

    def _position_type_to_str(self, position_type: int) -> str:
        """将持仓类型转换为字符串"""
        return "BUY" if position_type == 0 else "SELL"

    def _write_state_snapshot(self):
        """写入账户/挂单/持仓/历史成交快照供管理面板读取"""
        try:
            base_dir = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent.parent
            state = self._collect_state('master')
            state_path = base_dir / 'logs' / 'master_state.json'
            state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = state_path.with_suffix('.tmp')
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(state, f, ensure_ascii=False)
            os.replace(tmp_path, state_path)
        except Exception as e:
            self.logger.debug(f"Failed to write state snapshot: {e}")

    def _collect_state(self, role: str) -> dict:
        from datetime import datetime, timedelta
        state = {
            'role': role,
            'timestamp': time.time(),
            'account': {},
            'orders': [],
            'positions': [],
            'history': [],
            'signals': list(getattr(self, 'recent_signals', []))[-200:],
            'latency': self.latency.snapshot() if hasattr(self, 'latency') else {},
        }
        try:
            account = mt5.account_info()
            if account:
                state['account'] = {
                    'login': account.login,
                    'server': account.server,
                    'company': account.company,
                    'balance': account.balance,
                    'equity': account.equity,
                    'margin': account.margin,
                    'margin_free': account.margin_free,
                    'margin_level': account.margin_level,
                    'profit': account.profit,
                    'credit': getattr(account, 'credit', 0),
                    'currency': getattr(account, 'currency', ''),
                    'leverage': getattr(account, 'leverage', 0),
                }
        except Exception as e:
            self.logger.debug(f"State account failed: {e}")

        try:
            for o in (mt5.orders_get() or ()):
                state['orders'].append({
                    'ticket': o.ticket,
                    'symbol': o.symbol,
                    'type': o.type,
                    'type_name': self._order_type_to_str(o.type),
                    'volume': o.volume_current,
                    'price_open': o.price_open,
                    'sl': o.sl,
                    'tp': o.tp,
                    'magic': o.magic,
                    'comment': o.comment,
                    'time': getattr(o, 'time_setup', 0),
                })
        except Exception as e:
            self.logger.debug(f"State orders failed: {e}")

        try:
            for p in (mt5.positions_get() or ()):
                state['positions'].append({
                    'ticket': p.ticket,
                    'symbol': p.symbol,
                    'type': p.type,
                    'type_name': self._position_type_to_str(p.type),
                    'volume': p.volume,
                    'price_open': p.price_open,
                    'price_current': p.price_current,
                    'sl': p.sl,
                    'tp': p.tp,
                    'profit': p.profit,
                    'swap': p.swap,
                    'magic': p.magic,
                    'comment': p.comment,
                    'time': getattr(p, 'time', 0),
                })
        except Exception as e:
            self.logger.debug(f"State positions failed: {e}")

        try:
            time_to = datetime.now()
            time_from = time_to - timedelta(days=1)
            deals = mt5.history_deals_get(time_from, time_to) or ()
            entry_names = {
                getattr(mt5, 'DEAL_ENTRY_IN', 0): 'IN',
                getattr(mt5, 'DEAL_ENTRY_OUT', 1): 'OUT',
                getattr(mt5, 'DEAL_ENTRY_INOUT', 2): 'INOUT',
            }
            for d in list(deals)[-200:]:
                state['history'].append({
                    'deal': d.ticket,
                    'order': getattr(d, 'order', 0),
                    'position_id': getattr(d, 'position_id', 0),
                    'symbol': d.symbol,
                    'type': d.type,
                    'entry': d.entry,
                    'entry_name': entry_names.get(d.entry, str(d.entry)),
                    'volume': d.volume,
                    'price': d.price,
                    'profit': d.profit,
                    'commission': getattr(d, 'commission', 0),
                    'swap': getattr(d, 'swap', 0),
                    'time': getattr(d, 'time', 0),
                })
        except Exception as e:
            self.logger.debug(f"State history failed: {e}")

        return state

    def shutdown(self):
        """关闭服务"""
        self.logger.info("Shutting down Master Signal Sender...")
        if hasattr(self, 'latency'):
            self.latency.stop()
        print(f"\n{'='*60}")
        print(f"⏹️  Master 正在关闭...")
        self.running = False
        
        # 停止账户上报器
        if self.account_reporter:
            self.account_reporter.stop()
        
        if self.mqtt_client:
            self.mqtt_client.disconnect()
        
        mt5.shutdown()
        self.logger.info("Master Signal Sender stopped")
        print(f"✅ Master 已关闭")
        print(f"{'='*60}\n")


def main():
    """主函数"""
    sender = MasterSignalSender()
    sender.run()


if __name__ == "__main__":
    main()













