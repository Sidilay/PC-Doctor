"""
Модуль проверки накопителей (SSD / HDD) для проекта PC Doctor.

Получает список логических дисков (объём, занятое и свободное место) и
проводит безопасный тест скорости последовательной записи и чтения.
"""

import os
import tempfile
import threading
import time
import psutil

BYTES_IN_GB = 1024 ** 3
CHUNK_SIZE = 4 * 1024 * 1024  # Блок 4 МБ


def get_disks_info():
    """Возвращает список доступных разделов диска с объёмом и процентом заполнения."""
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append(
                {
                    "mount": part.mountpoint,
                    "fstype": part.fstype or "—",
                    "total_gb": usage.total / BYTES_IN_GB,
                    "used_gb": usage.used / BYTES_IN_GB,
                    "free_gb": usage.free / BYTES_IN_GB,
                    "percent": usage.percent,
                }
            )
        except (PermissionError, OSError):
            # Пропускаем недоступные или пустые съёмные дисководы
            continue
    return disks


class DiskTester:
    """Выполняет тест скорости записи и чтения на выбранном диске."""

    def __init__(self):
        self.is_running = False
        self.target_mount = "C:\\"
        self.size_mb = 128
        self.progress = 0.0
        self.write_speed = 0.0
        self.read_speed = 0.0
        self.stage = "Ожидание"
        self.status_text = "Готов к проверке скорости диска"

        self._stop_event = threading.Event()
        self._thread = None

    def start(self, mountpoint, size_mb=128):
        """Запускает тест скорости записи и чтения в фоновом потоке."""
        if self.is_running:
            return False

        try:
            free_mb = psutil.disk_usage(mountpoint).free / (1024 * 1024)
        except OSError:
            self.status_text = f"Не удалось получить доступ к диску {mountpoint}"
            return False

        if free_mb < size_mb * 2:
            self.status_text = f"Мало свободного места на {mountpoint} (нужно хотя бы {size_mb * 2} МБ)."
            return False

        self.is_running = True
        self.target_mount = mountpoint
        self.size_mb = size_mb
        self.progress = 0.0
        self.write_speed = 0.0
        self.read_speed = 0.0
        self.stage = "Подготовка..."
        self.status_text = f"Тест диска {mountpoint} ({size_mb} МБ)..."

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return True

    def _pick_temp_path(self):
        """Выбирает путь для временного файла на тестируемом диске."""
        system_drive = os.environ.get("SystemDrive", "C:").lower()
        if self.target_mount.lower().startswith(system_drive):
            # Для системного диска используем пользовательскую папку Temp,
            # чтобы не требовались права администратора на корень C:\.
            folder = tempfile.gettempdir()
        else:
            folder = self.target_mount
        return os.path.join(folder, f"_pc_doctor_disk_{os.getpid()}.tmp")

    def _run(self):
        """Записывает временный файл на диск, затем читает его и обязательно удаляет."""
        temp_path = self._pick_temp_path()
        total_bytes = self.size_mb * 1024 * 1024
        # Генерируем случайный блок до старта таймера (1 МБ x 4 = 4 МБ),
        # чтобы система не сжимала нули и не искажала скорость.
        block = os.urandom(1024 * 1024) * 4

        try:
            # Этап 1: Последовательная запись
            self.stage = "Запись тестового файла..."
            written = 0
            t_write_start = time.monotonic()

            with open(temp_path, "wb") as f:
                while written < total_bytes:
                    if self._stop_event.is_set():
                        self.status_text = "Тест диска остановлен пользователем"
                        return
                    chunk_len = min(CHUNK_SIZE, total_bytes - written)
                    f.write(block[:chunk_len])
                    written += chunk_len
                    self.progress = 0.5 * (written / total_bytes)

                # Сбрасываем буфер ОС на реальный диск, а не только в кеш ОЗУ
                f.flush()
                os.fsync(f.fileno())

            write_time = max(0.001, time.monotonic() - t_write_start)
            self.write_speed = self.size_mb / write_time

            # Этап 2: Последовательное чтение
            self.stage = "Чтение тестового файла..."
            read_total = 0
            t_read_start = time.monotonic()

            with open(temp_path, "rb") as f:
                while True:
                    if self._stop_event.is_set():
                        self.status_text = "Тест диска остановлен пользователем"
                        return
                    data = f.read(CHUNK_SIZE)
                    if not data:
                        break
                    read_total += len(data)
                    self.progress = 0.5 + 0.5 * min(1.0, read_total / total_bytes)

            read_time = max(0.001, time.monotonic() - t_read_start)
            self.read_speed = self.size_mb / read_time
            self.progress = 1.0
            self.stage = "Завершён"
            self.status_text = (
                f"Тест {self.target_mount} завершён: запись {self.write_speed:.0f} МБ/с, "
                f"чтение {self.read_speed:.0f} МБ/с"
            )
        except PermissionError:
            self.status_text = f"Нет прав на запись на диск {self.target_mount}."
        except OSError as exc:
            self.status_text = f"Ошибка проверки диска: {exc}"
        finally:
            # Гарантированно удаляем временный файл после теста или отмены
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            self.is_running = False

    def stop(self):
        """Останавливает тест диска и ждёт удаления временного файла."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=3.0)
        self.is_running = False
