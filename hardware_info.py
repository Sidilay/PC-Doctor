"""
Модуль сбора сведений о системе и системного мониторинга для проекта PC Doctor.

Собирает подробные характеристики компьютера (процессор, материнская плата,
BIOS, планки памяти, видеокарта) и обновляет текущие датчики нагрузки в фоне.
"""

from datetime import datetime
import json
import platform
import subprocess
import threading
import time
import winreg
import psutil

BYTES_IN_GB = 1024 ** 3


def _read_registry(path, key_name):
    """Безопасно читает строковое или числовое значение из реестра Windows."""
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
        value, _ = winreg.QueryValueEx(key, key_name)
        winreg.CloseKey(key)
        return str(value).strip()
    except OSError:
        return ""


def get_nvidia_gpu_stats():
    """
    Запрашивает температуру, загрузку и память видеокарты NVIDIA через nvidia-smi.
    Если видеокарта не от NVIDIA или утилита недоступна, возвращает None.
    """
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,temperature.gpu,utilization.gpu,driver_version",
                "--format=csv,noheader,nounits",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=2,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return None

        # Берём первую строку (основную видеокарту)
        parts = [p.strip() for p in result.stdout.strip().splitlines()[0].split(",")]
        if len(parts) < 6:
            return None

        return {
            "name": parts[0],
            "vram_total_mb": float(parts[1]),
            "vram_used_mb": float(parts[2]),
            "temp_c": float(parts[3]),
            "load_percent": float(parts[4]),
            "driver": parts[5],
        }
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _run_powershell_json(ps_command):
    """Выполняет короткий запрос через PowerShell (CIM) и возвращает Python-данные."""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_command],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return None
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def get_system_specs():
    """
    Собирает подробную информацию о железе для вкладки «О системе».
    """
    cpu_reg = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    bios_reg = r"HARDWARE\DESCRIPTION\System\BIOS"

    cpu_name = _read_registry(cpu_reg, "ProcessorNameString") or platform.processor() or "Неизвестно"
    cpu_vendor = _read_registry(cpu_reg, "VendorIdentifier") or "—"
    cpu_id = _read_registry(cpu_reg, "Identifier") or "—"
    base_mhz = _read_registry(cpu_reg, "~MHz")

    freq = psutil.cpu_freq()
    freq_max = f"{int(freq.max)} МГц" if (freq and freq.max > 0) else (f"{base_mhz} МГц" if base_mhz else "—")

    # Материнская плата и BIOS из реестра (работает мгновенно)
    board_maker = _read_registry(bios_reg, "BaseBoardManufacturer") or "—"
    board_model = _read_registry(bios_reg, "BaseBoardProduct") or "—"
    bios_vendor = _read_registry(bios_reg, "BIOSVendor") or "—"
    bios_version = _read_registry(bios_reg, "BIOSVersion") or "—"
    bios_date = _read_registry(bios_reg, "BIOSReleaseDate") or "—"

    # Информация о планках оперативной памяти
    memory = psutil.virtual_memory()
    ram_total_gb = memory.total / BYTES_IN_GB
    ram_sticks_text = f"{ram_total_gb:.1f} ГБ"

    sticks = _run_powershell_json(
        "Get-CimInstance Win32_PhysicalMemory | Select-Object Manufacturer, Capacity, Speed | ConvertTo-Json"
    )
    if sticks:
        if isinstance(sticks, dict):
            sticks = [sticks]
        first_maker = (sticks[0].get("Manufacturer") or "").strip()
        first_speed = sticks[0].get("Speed")
        stick_gb = int(round((sticks[0].get("Capacity") or 0) / BYTES_IN_GB))
        details = f"{len(sticks)} x {stick_gb} ГБ"
        if first_maker:
            details += f" {first_maker}"
        if first_speed:
            details += f" ({first_speed} МГц)"
        ram_sticks_text = details

    # Информация о видеокарте
    nv = get_nvidia_gpu_stats()
    if nv:
        gpu_name = nv["name"]
        gpu_vram = f"{nv['vram_total_mb'] / 1024:.1f} ГБ"
        gpu_driver = nv["driver"]
    else:
        gpu_data = _run_powershell_json(
            "Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion | ConvertTo-Json"
        )
        if isinstance(gpu_data, list) and gpu_data:
            gpu_data = gpu_data[0]
        if isinstance(gpu_data, dict):
            gpu_name = gpu_data.get("Name") or "Стандартный видеоадаптер"
            gpu_driver = gpu_data.get("DriverVersion") or "—"
        else:
            gpu_name = "Не определена"
            gpu_driver = "—"
        gpu_vram = "—"

    return {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "cpu_name": cpu_name,
        "cpu_vendor": cpu_vendor,
        "cpu_id": cpu_id,
        "cpu_cores": f"{psutil.cpu_count(logical=False) or 1} ядер / {psutil.cpu_count(logical=True) or 1} потоков",
        "cpu_freq_max": freq_max,
        "board": f"{board_maker} {board_model}".strip(),
        "bios": f"{bios_vendor}, версия {bios_version} ({bios_date})",
        "ram_total": f"{ram_total_gb:.1f} ГБ",
        "ram_sticks": ram_sticks_text,
        "gpu_name": gpu_name,
        "gpu_vram": gpu_vram,
        "gpu_driver": gpu_driver,
    }


class HardwareMonitor:
    """Фоновый монитор: каждую секунду обновляет загрузку CPU, RAM, GPU, диска и сети."""

    def __init__(self):
        psutil.cpu_percent(interval=None)
        self.cpu_percent = 0.0
        self.cpu_freq_mhz = 0.0
        self.ram_used_gb = 0.0
        self.ram_total_gb = psutil.virtual_memory().total / BYTES_IN_GB
        self.ram_percent = 0.0
        self.gpu_stats = None

        self.net_down_bps = 0.0
        self.net_up_bps = 0.0
        self.disk_read_mb_s = 0.0
        self.disk_write_mb_s = 0.0

        self._prev_net = self._safe_net_io()
        self._prev_disk = self._safe_disk_io()
        self._prev_time = time.monotonic()

        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @staticmethod
    def _safe_net_io():
        try:
            return psutil.net_io_counters()
        except OSError:
            return None

    @staticmethod
    def _safe_disk_io():
        try:
            return psutil.disk_io_counters()
        except OSError:
            return None

    def _loop(self):
        """Цикл сбора датчиков раз в 1 секунду в отдельном потоке."""
        while not self._stop_event.is_set():
            self.cpu_percent = psutil.cpu_percent(interval=None)

            try:
                freq = psutil.cpu_freq()
                self.cpu_freq_mhz = freq.current if freq else 0.0
            except OSError:
                self.cpu_freq_mhz = 0.0

            mem = psutil.virtual_memory()
            self.ram_used_gb = mem.used / BYTES_IN_GB
            self.ram_total_gb = mem.total / BYTES_IN_GB
            self.ram_percent = mem.percent

            now = time.monotonic()
            dt = max(0.1, now - self._prev_time)
            self._prev_time = now

            net_now = self._safe_net_io()
            if net_now is not None and self._prev_net is not None:
                self.net_down_bps = max(0.0, (net_now.bytes_recv - self._prev_net.bytes_recv) / dt)
                self.net_up_bps = max(0.0, (net_now.bytes_sent - self._prev_net.bytes_sent) / dt)
            self._prev_net = net_now

            disk_now = self._safe_disk_io()
            if disk_now is not None and self._prev_disk is not None:
                self.disk_read_mb_s = max(0.0, (disk_now.read_bytes - self._prev_disk.read_bytes) / dt / (1024 * 1024))
                self.disk_write_mb_s = max(0.0, (disk_now.write_bytes - self._prev_disk.write_bytes) / dt / (1024 * 1024))
            self._prev_disk = disk_now

            self.gpu_stats = get_nvidia_gpu_stats()
            self._stop_event.wait(1.0)

    def stop(self):
        """Останавливает фоновый опрос датчиков при закрытии программы."""
        self._stop_event.set()


def build_diagnostic_report(specs, hw, disks, cpu_tester, ram_tester, gpu_tester, disk_tester, net_tester):
    """Формирует понятный текстовый отчёт диагностики ПК для сохранения в .txt."""
    lines = [
        "========================================================",
        "         ОТЧЁТ ДИАГНОСТИКИ ПК — PC Doctor (by sidilay)  ",
        "========================================================",
        f"Дата и время: {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}",
        "",
        "--- СВЕДЕНИЯ О СИСТЕМЕ ---",
    ]
    if specs:
        lines.extend([
            f"Система:           {specs.get('os', '—')}",
            f"Процессор:         {specs.get('cpu_name', '—')} ({specs.get('cpu_cores', '—')})",
            f"Материнская плата: {specs.get('board', '—')}",
            f"BIOS:              {specs.get('bios', '—')}",
            f"Память (RAM):      {specs.get('ram_sticks', '—')}",
            f"Видеокарта:        {specs.get('gpu_name', '—')} ({specs.get('gpu_vram', '—')})",
        ])
    else:
        lines.append("Сведения ещё загружаются.")

    lines.extend([
        "",
        "--- ТЕКУЩИЙ МОНИТОРИНГ ---",
        f"Загрузка CPU: {hw.cpu_percent:.1f}% (частота: {hw.cpu_freq_mhz:.0f} МГц)",
        f"Загрузка RAM: {hw.ram_used_gb:.1f} / {hw.ram_total_gb:.1f} ГБ ({hw.ram_percent:.1f}%)",
    ])
    if hw.gpu_stats:
        g = hw.gpu_stats
        lines.append(f"Видеокарта:   {g['load_percent']:.0f}%, температура {g['temp_c']:.0f} °C")

    lines.append("")
    lines.append("--- ДИСКИ ---")
    for d in disks:
        lines.append(
            f"{d['mount']} ({d['fstype']}) — свободно {d['free_gb']:.1f} ГБ из {d['total_gb']:.1f} ГБ (занято {d['percent']:.0f}%)"
        )

    lines.extend([
        "",
        "--- РЕЗУЛЬТАТЫ ТЕСТОВ ---",
        f"Тест CPU:  {cpu_tester.status_text} | Баллы: {cpu_tester.score} | Ошибок: {cpu_tester.errors}",
        f"Тест RAM:  {ram_tester.status_text} | Скорость: {ram_tester.speed_mb_s:.0f} МБ/с | Ошибок: {ram_tester.errors}",
        f"Тест GPU:  {gpu_tester.status_text} | Средний FPS: {gpu_tester.avg_fps:.1f}",
        f"Тест Диск: {disk_tester.status_text}",
    ])

    net_stats = net_tester.get_stats()
    if net_stats and net_stats["avg"] is not None:
        lines.append(
            f"Тест Сети: {net_tester.last_host or '—'} | Средний пинг: {net_stats['avg']:.1f} мс | Потери: {net_stats['loss_pct']}%"
        )
    else:
        lines.append(f"Тест Сети: {net_tester.status_text}")

    lines.append("")
    lines.append("Репозиторий проекта: https://github.com/Sidilay/PC-Doctor")
    return "\n".join(lines)
