"""网络 / MQTT / MT5 延迟检测"""
import socket
import threading
import time


class LatencyTracker:
    """后台定期测量网络延迟，并保存最近一次结果"""

    def __init__(self, role, broker_host=None, broker_port=1883,
                 proxy_url=None, mqtt_client=None, interval=10, server_interval=30):
        self.role = role
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.proxy_url = (proxy_url or '').rstrip('/')
        self.mqtt_client = mqtt_client
        self.interval = interval
        self.server_interval = server_interval

        self.values = {
            'mqtt_rtt_ms': None,
            'mqtt_connect_ms': None,
            'broker_tcp_ms': None,
            'server_http_ms': None,
            'mt5_api_ms': None,
            'signal_latency_ms': None,
            'updated_at': None,
        }
        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()

    def set(self, key, value_ms):
        with self._lock:
            self.values[key] = round(float(value_ms), 2) if value_ms is not None else None
            self.values['updated_at'] = time.time()

    def snapshot(self):
        with self._lock:
            data = dict(self.values)
        if self.mqtt_client is not None:
            data['mqtt_rtt_ms'] = self.mqtt_client.latency_ms
            data['mqtt_connect_ms'] = self.mqtt_client.connect_latency_ms
        return data

    def _loop(self):
        last_server_check = 0.0
        while not self._stop_event.is_set():
            try:
                if self.mqtt_client is not None and self.mqtt_client.is_connected():
                    self.mqtt_client.send_latency_probe()
                    if self.mqtt_client.latency_ms is not None:
                        self.set('mqtt_rtt_ms', self.mqtt_client.latency_ms)
                    if self.mqtt_client.connect_latency_ms is not None:
                        self.set('mqtt_connect_ms', self.mqtt_client.connect_latency_ms)

                if self.broker_host:
                    ms = self._measure_tcp(self.broker_host, self.broker_port)
                    self.set('broker_tcp_ms', ms)

                now = time.time()
                if self.proxy_url and now - last_server_check >= self.server_interval:
                    ms = self._measure_http(self.proxy_url + '/health')
                    self.set('server_http_ms', ms)
                    last_server_check = now
            except Exception:
                pass
            self._stop_event.wait(self.interval)

    @staticmethod
    def _measure_tcp(host, port, timeout=3.0):
        start = time.perf_counter()
        try:
            sock = socket.create_connection((host, int(port)), timeout=timeout)
            sock.close()
            return (time.perf_counter() - start) * 1000.0
        except Exception:
            return None

    @staticmethod
    def _measure_http(url, timeout=3.0):
        start = time.perf_counter()
        try:
            try:
                import requests
                response = requests.get(url, timeout=timeout)
                status = response.status_code
                response.close()
            except ImportError:
                import urllib.request
                with urllib.request.urlopen(url, timeout=timeout) as response:
                    status = response.status
            if status < 500:
                return (time.perf_counter() - start) * 1000.0
            return None
        except Exception:
            return None
