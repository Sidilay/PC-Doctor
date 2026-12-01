"""
Модуль тестирования оперативной памяти (RAM) для проекта PC Doctor.

Выделяет заданный объём ОЗУ и многократно записывает/проверяет битовые
шаблоны 0xAA (10101010) и 0x55 (01010101), замеряя скорость и ошибки.
"""

import threading
import time
import psutil

CHUNK_SIZE = 8 * 1024 * 1024  # Проверяем память блоками по 8 МБ


class RamTester:
    """Выполняет тест стабильности и скорости оперативной памяти в отдельном потоке."""

    def __init__(self):
        self.is_running = False
        self.size_mb = 256
        self.duration = 30
        self.elapsed = 0.0
        self.passes = 0
        self.checked_mb = 0.0
        self.speed_mb_s = 0.0
        self.errors = 0
        self.current_stage = "Ожидание"
        self.status_text = "Готов к проверке памяти"

        self._stop_event = threading.Event()
        self._thread = None

    def start(self, size_mb=256, duration=30):
        """Запускает тест ОЗУ выбранного объёма на указанное время."""
        if self.is_running:
            return False

        available_mb = psutil.virtual_memory().available / (1024 * 1024)
        if size_mb > available_mb * 0.75:
            self.status_text = (
                f"Недостаточно свободной ОЗУ (доступно {available_mb:.0f} МБ). "
                "Выберите меньший объём."
            )
            return False

        self.is_running = True
        self.size_mb = size_mb
        self.duration = duration
        self.elapsed = 0.0
        self.passes = 0
        self.checked_mb = 0.0
        self.speed_mb_s = 0.0
        self.errors = 0
        self.current_stage = "Выделение памяти..."
        self.status_text = f"Тест ОЗУ ({size_mb} МБ) запущен..."

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return True

    def _run(self):
        """Основной цикл записи и проверки шаблонов в оперативной памяти."""
        total_bytes = self.size_mb * 1024 * 1024
        pat_aa = bytes([0xAA]) * CHUNK_SIZE
        pat_55 = bytes([0x55]) * CHUNK_SIZE
        buf = None
        start_time = time.monotonic()

        try:
            buf = bytearray(total_bytes)

            while not self._stop_event.is_set():
                if not self._run_pattern_pass(buf, total_bytes, pat_aa, "0xAA (10101010)", start_time):
                    break
                if not self._run_pattern_pass(buf, total_bytes, pat_55, "0x55 (01010101)", start_time):
                    break
                self.passes += 1

            self.elapsed = min(float(self.duration), time.monotonic() - start_time)
            if self._stop_event.is_set():
                self.status_text = f"Остановлен пользователем • Проходов: {self.passes}, ошибок: {self.errors}"
            else:
                self.status_text = f"Тест ОЗУ завершён! Проходов: {self.passes}, ошибок: {self.errors}"
        except MemoryError:
            self.status_text = "Ошибка нехватки памяти! Выберите меньший объём."
        finally:
            # Сразу освобождаем выделенную память
            buf = None
            self.current_stage = "Завершён"
            self.is_running = False

    def _run_pattern_pass(self, buf, total_bytes, pattern, label, start_time):
        """Записывает один шаблон по блокам, затем считывает и сверяет каждый блок."""
        self.current_stage = f"Запись шаблона {label}"
        for offset in range(0, total_bytes, CHUNK_SIZE):
            if self._stop_event.is_set() or (time.monotonic() - start_time) >= self.duration:
                return False

            end = min(total_bytes, offset + CHUNK_SIZE)
            chunk_len = end - offset
            buf[offset:end] = pattern[:chunk_len]

            self.elapsed = time.monotonic() - start_time
            self.checked_mb += chunk_len / (1024 * 1024)
            if self.elapsed > 0:
                self.speed_mb_s = self.checked_mb / self.elapsed

        self.current_stage = f"Проверка шаблона {label}"
        for offset in range(0, total_bytes, CHUNK_SIZE):
            if self._stop_event.is_set() or (time.monotonic() - start_time) >= self.duration:
                return False

            end = min(total_bytes, offset + CHUNK_SIZE)
            chunk_len = end - offset
            if buf[offset:end] != pattern[:chunk_len]:
                self.errors += 1

            self.elapsed = time.monotonic() - start_time
            self.checked_mb += chunk_len / (1024 * 1024)
            if self.elapsed > 0:
                self.speed_mb_s = self.checked_mb / self.elapsed

        return True

    def stop(self):
        """Останавливает тест ОЗУ и ждёт освобождения памяти."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=2.0)
        self.is_running = False
