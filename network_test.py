"""
Модуль проверки стабильности сети для проекта PC Doctor.

Поддерживает два режима измерения задержки:
1. TCP-пинг (точный, через socket) — измеряет время реального TCP-рукопожатия
   с сервером (порт 53 для DNS или 443/80 для сайтов). Помогает получить честный
   пинг даже если VPN или виртуальный адаптер перехватывают обычный ICMP ping.
2. ICMP (ping.exe, через subprocess) — классическая системная утилита Windows.
"""

import re
import socket
import subprocess
import threading
import time

POPULAR_DNS = [
    ("8.8.8.8 (Google DNS)", "8.8.8.8"),
    ("1.1.1.1 (Cloudflare DNS)", "1.1.1.1"),
    ("77.88.8.8 (Яндекс DNS)", "77.88.8.8"),
    ("9.9.9.9 (Quad9 DNS)", "9.9.9.9"),
]

DNS_IPS = {ip for _label, ip in POPULAR_DNS}


def is_valid_host(host):
    """Проверяет, что введённый адрес не пустой и не содержит лишних символов."""
    return bool(host and re.fullmatch(r"[A-Za-z0-9.\-:]{1,253}", host))


def parse_ping_replies(output_text):
    """
    Находит задержку каждого полученного ответа в выводе команды ping.

    Returns:
        list[tuple[float, bool]]: Список пар (задержка_мс, меньше_1_мс).
    """
    matches = re.findall(
        r"(?:время|time)\s*([=<])\s*(\d+(?:[.,]\d+)?)\s*(?:мс|ms)",
        output_text,
        flags=re.IGNORECASE,
    )
    replies = []
    for op, val_str in matches:
        val = float(val_str.replace(",", "."))
        is_sub = op == "<" and val <= 1.0
        replies.append((0.5 if is_sub else val, is_sub))
    return replies


def measure_tcp_ping(host, timeout_sec=2.0):
    """
    Замеряет реальную задержку TCP-подключения к узлу в миллисекундах.
    Для DNS-серверов использует порт 53, для обычных сайтов — 443 или 80.
    """
    if host in DNS_IPS:
        ports_to_try = (53, 443)
    else:
        ports_to_try = (443, 80, 53)

    last_error = "Узел не отвечает"
    for port in ports_to_try:
        start = time.perf_counter()
        sock = None
        try:
            sock = socket.create_connection((host, port), timeout=timeout_sec)
            latency_ms = (time.perf_counter() - start) * 1000.0
            return True, latency_ms, port, ""
        except OSError as exc:
            last_error = str(exc)
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    return False, None, ports_to_try[0], last_error


class NetworkTester:
    """Выполняет разовый тест (4 пакета) и непрерывный мониторинг задержки сети."""

    def __init__(self):
        self.is_running = False
        self.mode = None  # "single" или "monitor"
        self.probe_type = "tcp"  # "tcp" или "icmp"
        self.last_host = None
        self.history = []  # Список словарей {"ms": float|None, "sub": bool, "ok": bool}
        self.max_history = 30
        self.update_counter = 0
        self.last_log = "Выберите сервер и нажмите «Пинг (4 пакета)» или «Мониторинг»..."
        self.status_text = "Готов к проверке сети (8.8.8.8)"

        self._stop_event = threading.Event()
        self._current_proc = None
        self._thread = None

    def clear_history(self):
        """Очищает историю замеров для графика."""
        self.history = []
        self.update_counter += 1

    def get_stats(self):
        """Возвращает текущую, среднюю, мин/макс задержку и % потерь по истории."""
        if not self.history:
            return None

        ok_items = [item for item in self.history if item["ok"]]
        loss_pct = round(((len(self.history) - len(ok_items)) / len(self.history)) * 100)

        last = self.history[-1]
        if not ok_items:
            return {
                "last": last,
                "avg": None,
                "min": None,
                "max": None,
                "all_sub": False,
                "loss_pct": loss_pct,
            }

        values = [item["ms"] for item in ok_items]
        return {
            "last": last,
            "avg": sum(values) / len(values),
            "min": min(values),
            "max": max(values),
            "all_sub": all(item["sub"] for item in ok_items),
            "loss_pct": loss_pct,
        }

    def _prepare_run(self, host, probe_type):
        """Если пользователь сменил сервер или режим, очищает старый график."""
        if self.last_host != host or self.probe_type != probe_type:
            self.clear_history()
            self.last_host = host
            self.probe_type = probe_type

    def run_once(self, host, probe_type="tcp"):
        """Запускает одиночный тест (4 пакета) в фоновом потоке."""
        if self.is_running:
            return False
        self._prepare_run(host, probe_type)
        self.is_running = True
        self.mode = "single"
        self.status_text = f"Отправка 4 запросов ({probe_type.upper()}) на {host}..."
        self._stop_event.clear()

        self._thread = threading.Thread(
            target=self._worker_once, args=(host, probe_type), daemon=True
        )
        self._thread.start()
        return True

    def start_monitor(self, host, probe_type="tcp"):
        """Запускает непрерывный мониторинг задержки раз в 1 секунду."""
        if self.is_running:
            return False
        self._prepare_run(host, probe_type)
        self.is_running = True
        self.mode = "monitor"
        self.status_text = f"Мониторинг {host} ({probe_type.upper()}, 1 замер/сек)..."
        self._stop_event.clear()

        self._thread = threading.Thread(
            target=self._worker_monitor, args=(host, probe_type), daemon=True
        )
        self._thread.start()
        return True

    def stop(self):
        """Останавливает активную проверку сети и закрывает процесс ping."""
        self._stop_event.set()
        if self._current_proc is not None:
            try:
                self._current_proc.kill()
            except OSError:
                pass
        if self._thread is not None and self._thread.is_alive():
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=1.5)
        self.is_running = False
        self.mode = None

    def _run_icmp_ping(self, host, packets):
        """Запускает системную команду ping.exe через subprocess без окна консоли."""
        try:
            proc = subprocess.Popen(
                ["ping", "-n", str(packets), "-w", "1200", host],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self._current_proc = proc
            stdout_bytes, stderr_bytes = proc.communicate(timeout=10)
            self._current_proc = None

            if self._stop_event.is_set():
                return None, ""

            text = (stdout_bytes or stderr_bytes).decode("oem", errors="replace").strip()
            replies = parse_ping_replies(text)
            return replies, text
        except (OSError, subprocess.SubprocessError):
            self._current_proc = None
            return [], "Ошибка запуска утилиты ping."

    def _append_point(self, ms, is_sub, ok):
        """Добавляет точку в историю (не более 30 последних значений)."""
        self.history.append({"ms": ms, "sub": is_sub, "ok": ok})
        if len(self.history) > self.max_history:
            self.history = self.history[-self.max_history:]
        self.update_counter += 1

    def _worker_once(self, host, probe_type):
        """Поток одиночного теста (4 замера)."""
        if probe_type == "tcp":
            lines = [f"TCP-пинг узла {host} (4 подключения):"]
            success_count = 0
            for idx in range(1, 5):
                if self._stop_event.is_set():
                    break
                ok, ms, port, err = measure_tcp_ping(host)
                if ok:
                    success_count += 1
                    self._append_point(ms, False, True)
                    lines.append(f"  Пакет {idx}: {host}:{port} — задержка {ms:.1f} мс")
                else:
                    self._append_point(None, False, False)
                    lines.append(f"  Пакет {idx}: нет ответа ({err})")
                if idx < 4 and self._stop_event.wait(0.2):
                    break

            self.last_log = "\n".join(lines)
            if success_count > 0:
                self.status_text = f"Узел {host} ответил ({success_count} из 4 запросов)"
            else:
                self.status_text = f"Узел {host} не отвечает по TCP"
        else:
            replies, text = self._run_icmp_ping(host, packets=4)
            if replies is not None:
                self.last_log = text or "Нет ответа от сервера."
                if replies:
                    for ms, is_sub in replies:
                        self._append_point(ms, is_sub, True)
                    self.status_text = f"ICMP {host}: получено {len(replies)} из 4 ответов"
                else:
                    self._append_point(None, False, False)
                    self.status_text = f"Узел {host} не отвечает по ICMP"

        self.is_running = False
        self.mode = None

    def _worker_monitor(self, host, probe_type):
        """Поток живого мониторинга (1 замер в секунду)."""
        log_lines = []
        step_num = 0

        while not self._stop_event.is_set():
            step_start = time.monotonic()
            step_num += 1

            if probe_type == "tcp":
                ok, ms, port, err = measure_tcp_ping(host)
                if self._stop_event.is_set():
                    break
                if ok:
                    self._append_point(ms, False, True)
                    log_lines.append(f"#{step_num} TCP {host}:{port} -> {ms:.1f} мс")
                else:
                    self._append_point(None, False, False)
                    log_lines.append(f"#{step_num} TCP {host} -> потеря ({err})")
                if len(log_lines) > 25:
                    log_lines = log_lines[-25:]
                self.last_log = "\n".join(log_lines)
            else:
                replies, text = self._run_icmp_ping(host, packets=1)
                if self._stop_event.is_set() or replies is None:
                    break
                if replies:
                    ms, is_sub = replies[0]
                    self._append_point(ms, is_sub, True)
                    label = "< 1 мс" if is_sub else f"{ms:.1f} мс"
                    self.last_log = f"ICMP #{step_num} {host}: {label}\n\n{text}"
                else:
                    self._append_point(None, False, False)
                    self.last_log = f"ICMP #{step_num} {host}: потеря пакета!\n\n{text}"

            wait_left = max(0.05, 1.0 - (time.monotonic() - step_start))
            self._stop_event.wait(wait_left)

        self.status_text = "Мониторинг остановлен"
        self.is_running = False
        self.mode = None
