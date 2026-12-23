"""
MQTT Client Module for TradeMind MT5
Handles MQTT communication between master and slave servers
"""

import paho.mqtt.client as mqtt
import json
import time
from typing import Callable, Optional, Dict, Any
from common.utils import setup_logger


class MQTTClient:
    """MQTT客户端封装类"""

    def __init__(self, config: Dict[str, Any], is_master: bool = True):
        """
        初始化MQTT客户端

        Args:
            config: MQTT配置字典
            is_master: 是否为主服务器
        """
        self.config = config
        self.is_master = is_master
        self.logger = setup_logger(
            "mqtt_client",
            f"logs/mqtt_{'master' if is_master else 'slave'}.log"
        )

        # MQTT配置
        self.broker = config['broker']
        self.port = config.get('port', 1883)
        self.client_id = config['client_id']
        self.topic_prefix = config.get('topic_prefix', 'trademind/signals')
        
        # username 将从 MT5 动态获取
        self.username = None

        # 延迟检测
        self.latency_ms = None
        self.connect_latency_ms = None
        self._latency_topic = f"{self.topic_prefix}/_latency/{self.client_id}"

        # 创建MQTT客户端
        self.client = mqtt.Client(client_id=self.client_id)
        
        # 注意：不在这里设置认证，等待 MT5 账号获取后再设置

        # 设置回调
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.on_publish = self._on_publish

        # 消息回调函数
        self.message_callback: Optional[Callable] = None

        # 连接状态
        self.connected = False

    def set_credentials_from_mt5(self, mt5_account_id: int):
        """
        从 MT5 账号设置 MQTT 认证信息
        
        Args:
            mt5_account_id: MT5 账号 ID
        """
        self.username = str(mt5_account_id)
        self.client.username_pw_set(self.username, None)  # password=None
        self.logger.info(f"MQTT 认证已设置: username={self.username} (MT5账号)")

    def _on_connect(self, client, userdata, flags, rc):
        """连接成功回调"""
        if rc == 0:
            self.connected = True
            self.logger.info(f"Successfully connected to MQTT broker: {self.broker}:{self.port}")
            self.logger.info(f"Authenticated as: {self.username}")

            # 延迟探测主题（所有客户端）
            self.client.subscribe(self._latency_topic)

            # 订阅主题(从服务器需要订阅)
            if not self.is_master:
                subscribe_topic = f"{self.topic_prefix}/#"
                self.client.subscribe(subscribe_topic)
                self.logger.info(f"Subscribed to topic: {subscribe_topic}")
        else:
            self.logger.error(f"Failed to connect with code: {rc}")

    def _on_disconnect(self, client, userdata, rc):
        """断开连接回调"""
        self.connected = False
        self.logger.warning(f"Disconnected from MQTT broker with code: {rc}")

    def _on_message(self, client, userdata, msg):
        """收到消息回调"""
        try:
            payload = json.loads(msg.payload.decode('utf-8'))

            if msg.topic == self._latency_topic:
                sent_at = payload.get('ts')
                if sent_at:
                    self.latency_ms = max(0.0, (time.time() - float(sent_at)) * 1000.0)
                return

            self.logger.debug(f"Received message on {msg.topic}")

            if self.message_callback:
                self.message_callback(msg.topic, payload)
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")

    def _on_publish(self, client, userdata, mid):
        """发布消息回调"""
        self.logger.debug(f"Message published with mid: {mid}")

    def connect(self) -> bool:
        """
        连接到MQTT broker
        
        Returns:
            bool: 是否成功连接
        """
        try:
            self.logger.info(f"Connecting to MQTT broker: {self.broker}:{self.port}")
            connect_start = time.perf_counter()
            self.client.connect(self.broker, self.port, 60)
            self.connect_latency_ms = round((time.perf_counter() - connect_start) * 1000.0, 2)
            self.client.loop_start()

            # 等待连接
            timeout = 10
            start_time = time.time()
            while not self.connected and time.time() - start_time < timeout:
                time.sleep(0.1)

            if not self.connected:
                raise TimeoutError("Connection timeout")

            return True

        except Exception as e:
            self.logger.error(f"Failed to connect to MQTT broker: {e}")
            return False

    def connect_and_subscribe(self, topic: str) -> bool:
        """
        连接并订阅主题
        
        Args:
            topic: 要订阅的主题
            
        Returns:
            bool: 是否成功
        """
        if not self.connect():
            return False
        
        try:
            self.client.subscribe(topic)
            self.logger.info(f"Subscribed to: {topic}")
            return True
        except Exception as e:
            self.logger.error(f"Failed to subscribe: {e}")
            return False

    def disconnect(self):
        """断开MQTT连接"""
        self.client.loop_stop()
        self.client.disconnect()
        self.logger.info("Disconnected from MQTT broker")

    def publish(self, topic: str, message: str, qos: int = 1, retain: bool = False) -> bool:
        """
        发布消息

        Args:
            topic: 主题
            message: 消息内容
            qos: QoS级别 (0, 1, 2)
            retain: 是否保留消息
            
        Returns:
            bool: 是否成功
        """
        if not self.connected:
            self.logger.warning("Not connected to MQTT broker")
            return False

        try:
            result = self.client.publish(topic, message, qos=qos, retain=retain)
            self.logger.debug(f"Published to {topic}")
            return result.rc == 0
        except Exception as e:
            self.logger.error(f"Failed to publish message: {e}")
            return False

    def send_latency_probe(self):
        """发送 MQTT 延迟探测消息（通过订阅回环测量 RTT）"""
        if not self.connected:
            return
        try:
            payload = json.dumps({'ts': time.time(), 'client_id': self.client_id})
            self.client.publish(self._latency_topic, payload, qos=0)
        except Exception as e:
            self.logger.debug(f"Failed to send latency probe: {e}")

    def set_message_callback(self, callback: Callable):
        """
        设置消息回调函数

        Args:
            callback: 回调函数,接收(topic, payload)参数
        """
        self.message_callback = callback

    def is_connected(self) -> bool:
        """检查是否已连接"""
        return self.connected