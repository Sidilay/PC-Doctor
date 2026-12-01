"""
Модуль стресс-теста процессора (CPU) для проекта PC Doctor.

Запускает математическую нагрузку на всех логических ядрах через multiprocessing
и параллельно проверяет точность вычислений (счётчик ошибок стабильности).
"""

import math
import multiprocessing
import os
import queue
import threading
import time

OPERATIONS_PER_BATCH = 10_000


def _calc_reference():
    """Небольшая контрольная формула для проверки процессора на ошибки расчётов."""
    s = 1.0
    for i in range(1, 101):
        s = math.sqrt(s + i) + abs(math.sin(i) * math.cos(i))
    return s


def cpu_worker(stop_event, result_queue):
    """
    Функция-воркер, работающая в отдельном процессе на одном ядре CPU.
    """
    expected = _calc_reference()
    batches = 0
    errors = 0
    last_send = time.monotonic()
    acc = 1.0

    try:
        while not stop_event.is_set():
            # Основная математическая нагрузка (корни и тригонометрия)
            for i in range(1, OPERATIONS_PER_BATCH + 1):
                acc = math.sqrt(acc + i) + abs(math.sin(i) * math.cos(i))

            # Проверка стабильности: совпадает ли контрольный расчёт с эталоном
            if abs(_calc_reference() - expected) > 1e-9:
                errors += 1

            batches += 1

            # Отправляем накопленный прогресс раз в 0.25 секунды, чтобы не перегружать очередь
            now = time.monotonic()
            if now - last_send >= 0.25:
                result_queue.put((batches, errors))
                batches = 0
                errors = 0
                last_send = now

        if batches > 0 or errors > 0:
            result_queue.put((batches, errors))
    except KeyboardInterrupt:
        pass


class CpuTester:
    """Управляет запуском, таймером и остановкой стресс-теста CPU."""

    def __init__(self):
        self.num_cores = os.cpu_count() or 1
        self.is_running = False
        self.duration = 30
        self.elapsed = 0.0
        self.score = 0
        self.errors = 0
        self.stopped_manually = False
        self.status_text = "Готов к запуску"

        self._stop_event = None
        self._result_queue = None
        self._processes = []
        self._thread = None

    def start(self, duration=30):
        """Запускает стресс-тест на всех логических ядрах на заданное время."""
        if self.is_running:
            return False

        self.is_running = True
        self.duration = duration
        self.elapsed = 0.0
        self.score = 0
        self.errors = 0
        self.stopped_manually = False
        self.status_text = f"Тест идёт (нагрузка на {self.num_cores} потоков)..."

        self._stop_event = multiprocessing.Event()
        self._result_queue = multiprocessing.Queue()
        self._processes = []

        for _ in range(self.num_cores):
            proc = multiprocessing.Process(
                target=cpu_worker,
                args=(self._stop_event, self._result_queue),
                daemon=True,
            )
            proc.start()
            self._processes.append(proc)

        self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()
        return True

    def _monitor_loop(self):
        """Фоновый поток: следит за временем, собирает баллы и завершает процессы."""
        start_time = time.monotonic()

        while not self._stop_event.is_set():
            self.elapsed = time.monotonic() - start_time
            self._read_queue()

            if self.elapsed >= self.duration:
                self.elapsed = float(self.duration)
                self._stop_event.set()
                break

            time.sleep(0.1)

        self._cleanup_processes()
        self._read_queue()

        if self.stopped_manually:
            self.status_text = f"Остановлен вручную ({self.elapsed:.1f} из {self.duration} сек)"
        else:
            self.status_text = f"Тест завершён за {self.duration} сек! Ошибок: {self.errors}"

        self.is_running = False

    def _read_queue(self):
        """Забирает новые пакеты и ошибки из очереди от всех дочерних процессов."""
        if self._result_queue is None:
            return
        while True:
            try:
                batches, errs = self._result_queue.get_nowait()
                self.score += batches
                self.errors += errs
            except queue.Empty:
                break

    def _cleanup_processes(self):
        """Гарантированно завершает все дочерние процессы CPU."""
        if self._stop_event is not None:
            self._stop_event.set()

        for proc in self._processes:
            proc.join(timeout=0.15)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=0.4)
            if proc.is_alive():
                proc.kill()
                proc.join(timeout=0.4)

        self._processes = []

    def stop(self):
        """Останавливает тест вручную или при закрытии главного окна."""
        if not self.is_running:
            return

        self.stopped_manually = True
        if self._stop_event is not None:
            self._stop_event.set()

        if self._thread is not None and self._thread.is_alive():
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=2.0)

        self._cleanup_processes()
        self.is_running = False
