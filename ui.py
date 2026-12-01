"""
Главный модуль графического интерфейса (GUI) для проекта «PC Doctor».

Интерфейс разделён на две части:
- Слева расположено боковое меню с переключением разделов и сохранением отчёта.
- Справа отображается выбранный инструмент (Мониторинг, О системе,
  Тест CPU, Тест RAM, Тест GPU, Диски, Тест Сети).
"""

import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser
import customtkinter as ctk

from cpu_test import CpuTester
from disk_test import DiskTester, get_disks_info
from gpu_test import GpuTester
from hardware_info import HardwareMonitor, build_diagnostic_report, get_system_specs
from network_test import POPULAR_DNS, NetworkTester, is_valid_host
from ram_test import RamTester

GITHUB_URL = "https://github.com/Sidilay/PC-Doctor"


def _resource_path(filename):
    """Возвращает путь к файлу ресурсов при обычном запуске и внутри .exe (PyInstaller)."""
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, filename)


def _fmt_rate(bytes_per_sec):
    """Форматирует скорость сети в КБ/с или МБ/с."""
    kb_s = bytes_per_sec / 1024.0
    if kb_s >= 1024.0:
        return f"{kb_s / 1024.0:.1f} МБ/с"
    return f"{kb_s:.0f} КБ/с"


def _load_color(percent):
    """Возвращает цвет полосы прогресса в зависимости от % загрузки."""
    if percent < 50:
        return "#22C55E"
    if percent < 85:
        return "#F59E0B"
    return "#EF4444"


def _ping_color(ms, ok=True):
    """Возвращает цвет столбика пинга в зависимости от задержки."""
    if not ok or ms is None:
        return "#EF4444"
    if ms < 50:
        return "#22C55E"
    if ms < 120:
        return "#F59E0B"
    return "#EF4444"


def _fmt_ms(ms, is_sub=False):
    """Красиво форматирует задержку в миллисекундах."""
    if is_sub or (ms is not None and ms < 0.5):
        return "< 1 мс"
    if ms is None:
        return "—"
    if ms < 10.0:
        return f"{ms:.1f} мс"
    return f"{int(round(ms))} мс"


class PCDoctorApp(ctk.CTk):
    """Главное окно приложения «PC Doctor»."""

    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__()

        self.title("PC Doctor — Диагностика и тестирование ПК")
        self.geometry("920x660")
        self.minsize(840, 590)

        icon_file = _resource_path("pc_doctor.ico")
        if os.path.exists(icon_file):
            try:
                self.iconbitmap(icon_file)
            except Exception:
                pass

        self._is_closing = False
        self._after_id = None

        # Создаём модули для всех тестов и мониторинга
        self.hw_monitor = HardwareMonitor()
        self.cpu_tester = CpuTester()
        self.ram_tester = RamTester()
        self.gpu_tester = GpuTester()
        self.disk_tester = DiskTester()
        self.network_tester = NetworkTester()

        self._dns_map = dict(POPULAR_DNS)
        self._disks_info = get_disks_info()
        self._specs_data = None
        self._specs_applied = False
        self._last_net_count = -1

        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        self._build_layout()
        self._build_monitor_page()
        self._build_specs_page()
        self._build_cpu_page()
        self._build_ram_page()
        self._build_gpu_page()
        self._build_disk_page()
        self._build_network_page()

        self._show_page("monitor")
        self._load_specs_async()
        self._refresh_ui()

    # ------------------------------------------------------------------
    # Общий каркас окна и вспомогательные функции для интерфейса
    # ------------------------------------------------------------------

    def _build_layout(self):
        """Создаёт боковую панель навигации слева и рабочую область справа."""
        self.sidebar = ctk.CTkFrame(self, width=195, corner_radius=0, fg_color="#111827")
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        ctk.CTkLabel(
            self.sidebar,
            text="PC Doctor",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).pack(anchor="w", padx=18, pady=(20, 2))

        ctk.CTkLabel(
            self.sidebar,
            text="Диагностика и тесты ПК",
            font=ctk.CTkFont(size=12),
            text_color="#94A3B8",
        ).pack(anchor="w", padx=18, pady=(0, 18))

        self.nav_buttons = {}
        menu_items = [
            ("monitor", "Мониторинг"),
            ("specs", "О системе"),
            ("cpu", "Тест CPU"),
            ("ram", "Тест RAM"),
            ("gpu", "Тест GPU"),
            ("disk", "Диски"),
            ("network", "Тест Сети"),
        ]
        for key, title in menu_items:
            btn = ctk.CTkButton(
                self.sidebar,
                text=title,
                height=36,
                anchor="w",
                corner_radius=8,
                fg_color="transparent",
                hover_color="#1E293B",
                font=ctk.CTkFont(size=14, weight="bold"),
                command=lambda k=key: self._show_page(k),
            )
            btn.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[key] = btn

        ctk.CTkButton(
            self.sidebar,
            text="GitHub: Sidilay/PC-Doctor",
            height=24,
            anchor="w",
            corner_radius=6,
            fg_color="transparent",
            hover_color="#1E293B",
            text_color="#38BDF8",
            font=ctk.CTkFont(size=11, underline=True),
            command=lambda: webbrowser.open(GITHUB_URL),
        ).pack(side="bottom", fill="x", padx=12, pady=(0, 10))

        ctk.CTkLabel(
            self.sidebar,
            text="by sidilay",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#64748B",
        ).pack(side="bottom", anchor="w", padx=18, pady=(6, 0))

        ctk.CTkButton(
            self.sidebar,
            text="Сохранить отчёт (.txt)",
            height=34,
            corner_radius=8,
            fg_color="#1E293B",
            hover_color="#334155",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._save_report,
        ).pack(side="bottom", fill="x", padx=12, pady=(0, 6))

        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.pack(side="right", fill="both", expand=True, padx=16, pady=14)

        self.pages = {}
        self.current_page = "monitor"
        for key, _title in menu_items:
            self.pages[key] = ctk.CTkFrame(self.content, fg_color="transparent")

    def _show_page(self, page_key):
        """Показывает выбранную вкладку и подсвечивает активную кнопку в меню."""
        self.current_page = page_key
        for key, frame in self.pages.items():
            if key == page_key:
                frame.pack(fill="both", expand=True)
                self.nav_buttons[key].configure(fg_color="#1D4ED8", hover_color="#1D4ED8")
            else:
                frame.pack_forget()
                self.nav_buttons[key].configure(fg_color="transparent", hover_color="#1E293B")

    def _make_card(self, parent, title):
        """Создаёт аккуратную тёмную карточку с заголовком."""
        card = ctk.CTkFrame(parent, corner_radius=10)
        card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(12, 6))
        return card

    def _make_stat_tile(self, parent, title):
        """Создаёт компактную плитку с названием показателя и крупным значением."""
        tile = ctk.CTkFrame(parent, corner_radius=8)
        tile.pack(side="left", fill="both", expand=True, padx=4)
        ctk.CTkLabel(
            tile, text=title, font=ctk.CTkFont(size=12), text_color="#94A3B8"
        ).pack(anchor="w", padx=12, pady=(10, 2))
        val = ctk.CTkLabel(
            tile, text="—", font=ctk.CTkFont(size=18, weight="bold"), text_color="#38BDF8"
        )
        val.pack(anchor="w", padx=12, pady=(0, 10))
        return val

    # ------------------------------------------------------------------
    # Страница 1: Мониторинг (CPU, RAM, GPU)
    # ------------------------------------------------------------------

    def _build_monitor_page(self):
        page = self.pages["monitor"]
        ctk.CTkLabel(
            page, text="Мониторинг системы", font=ctk.CTkFont(size=20, weight="bold")
        ).pack(anchor="w", pady=(0, 10))

        # CPU
        cpu_card = self._make_card(page, "Процессор (CPU)")
        self.mon_cpu_lbl = ctk.CTkLabel(cpu_card, text="0.0 %", font=ctk.CTkFont(size=16, weight="bold"))
        self.mon_cpu_lbl.pack(anchor="w", padx=16, pady=(0, 4))
        self.mon_cpu_bar = ctk.CTkProgressBar(cpu_card, height=14)
        self.mon_cpu_bar.pack(fill="x", padx=16, pady=(0, 6))
        self.mon_cpu_bar.set(0.0)
        self.mon_cpu_sub = ctk.CTkLabel(cpu_card, text="Частота: —", font=ctk.CTkFont(size=12), text_color="#94A3B8")
        self.mon_cpu_sub.pack(anchor="w", padx=16, pady=(0, 12))

        # RAM
        ram_card = self._make_card(page, "Оперативная память (RAM)")
        self.mon_ram_lbl = ctk.CTkLabel(ram_card, text="0.0 / 0.0 ГБ (0 %)", font=ctk.CTkFont(size=16, weight="bold"))
        self.mon_ram_lbl.pack(anchor="w", padx=16, pady=(0, 4))
        self.mon_ram_bar = ctk.CTkProgressBar(ram_card, height=14)
        self.mon_ram_bar.pack(fill="x", padx=16, pady=(0, 6))
        self.mon_ram_bar.set(0.0)
        ctk.CTkLabel(
            ram_card, text="Обновляется автоматически каждую секунду", font=ctk.CTkFont(size=12), text_color="#94A3B8"
        ).pack(anchor="w", padx=16, pady=(0, 12))

        # GPU
        gpu_card = self._make_card(page, "Видеокарта (GPU)")
        self.mon_gpu_lbl = ctk.CTkLabel(gpu_card, text="Поиск датчиков...", font=ctk.CTkFont(size=16, weight="bold"))
        self.mon_gpu_lbl.pack(anchor="w", padx=16, pady=(0, 4))
        self.mon_gpu_bar = ctk.CTkProgressBar(gpu_card, height=14)
        self.mon_gpu_bar.pack(fill="x", padx=16, pady=(0, 6))
        self.mon_gpu_bar.set(0.0)
        self.mon_gpu_sub = ctk.CTkLabel(
            gpu_card, text="Датчики температуры и загрузки (NVIDIA)", font=ctk.CTkFont(size=12), text_color="#94A3B8"
        )
        self.mon_gpu_sub.pack(anchor="w", padx=16, pady=(0, 10))

        # Скорость сети и активность диска
        io_row = ctk.CTkFrame(page, fg_color="transparent")
        io_row.pack(fill="x", pady=(0, 6))
        self.mon_net_tile = self._make_stat_tile(io_row, "Сеть (приём / отдача)")
        self.mon_disk_tile = self._make_stat_tile(io_row, "Диск (чтение / запись)")

    # ------------------------------------------------------------------
    # Страница 2: О системе (характеристики железа)
    # ------------------------------------------------------------------

    def _build_specs_page(self):
        page = self.pages["specs"]
        top = ctk.CTkFrame(page, fg_color="transparent")
        top.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(top, text="Сведения о системе", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
        ctk.CTkButton(top, text="Обновить", width=110, height=32, command=self._load_specs_async).pack(side="right")

        scroll = ctk.CTkScrollableFrame(page, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        self.specs_labels = {}
        sections = [
            ("Процессор (CPU)", [("Модель", "cpu_name"), ("Производитель", "cpu_vendor"), ("Архитектура", "cpu_id"), ("Конфигурация", "cpu_cores"), ("Частота", "cpu_freq_max")]),
            ("Материнская плата и BIOS", [("Плата", "board"), ("BIOS", "bios"), ("Система", "os")]),
            ("Оперативная память (RAM)", [("Общий объём", "ram_total"), ("Модули памяти", "ram_sticks")]),
            ("Видеокарта (GPU)", [("Видеоадаптер", "gpu_name"), ("Видеопамять", "gpu_vram"), ("Версия драйвера", "gpu_driver")]),
        ]
        for card_title, fields in sections:
            card = self._make_card(scroll, card_title)
            for label_text, key in fields:
                row = ctk.CTkFrame(card, fg_color="transparent")
                row.pack(fill="x", padx=16, pady=2)
                ctk.CTkLabel(
                    row, text=f"{label_text}:", width=165, anchor="w", font=ctk.CTkFont(size=13), text_color="#94A3B8"
                ).pack(side="left")
                val_lbl = ctk.CTkLabel(
                    row, text="Загрузка...", anchor="w", font=ctk.CTkFont(size=13, weight="bold")
                )
                val_lbl.pack(side="left", fill="x", expand=True)
                self.specs_labels[key] = val_lbl
            ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

    def _load_specs_async(self):
        """Запускает сбор характеристик ПК в фоновом потоке, чтобы окно не зависло."""
        self._specs_data = None
        self._specs_applied = False
        for lbl in self.specs_labels.values():
            lbl.configure(text="Загрузка...")
        threading.Thread(target=self._specs_worker, daemon=True).start()

    def _specs_worker(self):
        self._specs_data = get_system_specs()

    # ------------------------------------------------------------------
    # Страница 3: Тест CPU
    # ------------------------------------------------------------------

    def _build_cpu_page(self):
        page = self.pages["cpu"]
        ctk.CTkLabel(page, text="Стресс-тест процессора (CPU)", font=ctk.CTkFont(size=20, weight="bold")).pack(
            anchor="w", pady=(0, 10)
        )

        ctrl = self._make_card(page, f"Нагрузка на все {self.cpu_tester.num_cores} логических ядер + проверка ошибок")
        row = ctk.CTkFrame(ctrl, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(2, 12))

        ctk.CTkLabel(row, text="Длительность:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 8))
        self.cpu_dur_var = ctk.StringVar(value="30 сек")
        ctk.CTkOptionMenu(row, values=["15 сек", "30 сек", "60 сек"], variable=self.cpu_dur_var, width=110).pack(
            side="left", padx=(0, 12)
        )

        self.cpu_start_btn = ctk.CTkButton(row, text="Старт", width=120, command=self._start_cpu_test)
        self.cpu_start_btn.pack(side="left", padx=(0, 8))
        self.cpu_stop_btn = ctk.CTkButton(
            row, text="Стоп", width=110, fg_color="#DC2626", hover_color="#B91C1C", state="disabled", command=self.cpu_tester.stop
        )
        self.cpu_stop_btn.pack(side="left")

        self.cpu_status_lbl = ctk.CTkLabel(ctrl, text="Статус: готов к запуску", font=ctk.CTkFont(size=14, weight="bold"))
        self.cpu_status_lbl.pack(anchor="w", padx=16, pady=(0, 6))
        self.cpu_bar = ctk.CTkProgressBar(ctrl, height=14)
        self.cpu_bar.pack(fill="x", padx=16, pady=(0, 14))
        self.cpu_bar.set(0.0)

        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 10))
        self.cpu_score_tile = self._make_stat_tile(tiles, "Производительность (Score)")
        self.cpu_err_tile = self._make_stat_tile(tiles, "Ошибки вычислений")
        self.cpu_load_tile = self._make_stat_tile(tiles, "Загрузка CPU")

    def _start_cpu_test(self):
        duration = int(self.cpu_dur_var.get().split()[0])
        self.cpu_tester.start(duration=duration)

    # ------------------------------------------------------------------
    # Страница 4: Тест RAM
    # ------------------------------------------------------------------

    def _build_ram_page(self):
        page = self.pages["ram"]
        ctk.CTkLabel(page, text="Тест оперативной памяти (RAM)", font=ctk.CTkFont(size=20, weight="bold")).pack(
            anchor="w", pady=(0, 10)
        )

        ctrl = self._make_card(page, "Проверка памяти шаблонами 0xAA и 0x55 (на уровне ОС)")
        row = ctk.CTkFrame(ctrl, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(2, 12))

        ctk.CTkLabel(row, text="Объём:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 6))
        self.ram_size_var = ctk.StringVar(value="256 МБ")
        ctk.CTkOptionMenu(
            row, values=["128 МБ", "256 МБ", "512 МБ", "1024 МБ"], variable=self.ram_size_var, width=105
        ).pack(side="left", padx=(0, 12))

        ctk.CTkLabel(row, text="Время:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 6))
        self.ram_dur_var = ctk.StringVar(value="30 сек")
        ctk.CTkOptionMenu(row, values=["15 сек", "30 сек", "60 сек"], variable=self.ram_dur_var, width=95).pack(
            side="left", padx=(0, 12)
        )

        self.ram_start_btn = ctk.CTkButton(row, text="Старт", width=110, command=self._start_ram_test)
        self.ram_start_btn.pack(side="left", padx=(0, 8))
        self.ram_stop_btn = ctk.CTkButton(
            row, text="Стоп", width=100, fg_color="#DC2626", hover_color="#B91C1C", state="disabled", command=self.ram_tester.stop
        )
        self.ram_stop_btn.pack(side="left")

        self.ram_status_lbl = ctk.CTkLabel(ctrl, text="Статус: готов к проверке", font=ctk.CTkFont(size=14, weight="bold"))
        self.ram_status_lbl.pack(anchor="w", padx=16, pady=(0, 6))
        self.ram_bar = ctk.CTkProgressBar(ctrl, height=14)
        self.ram_bar.pack(fill="x", padx=16, pady=(0, 14))
        self.ram_bar.set(0.0)

        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 10))
        self.ram_speed_tile = self._make_stat_tile(tiles, "Скорость работы")
        self.ram_passes_tile = self._make_stat_tile(tiles, "Полных проходов")
        self.ram_err_tile = self._make_stat_tile(tiles, "Ошибки памяти")

    def _start_ram_test(self):
        size_mb = int(self.ram_size_var.get().split()[0])
        duration = int(self.ram_dur_var.get().split()[0])
        self.ram_tester.start(size_mb=size_mb, duration=duration)

    # ------------------------------------------------------------------
    # Страница 5: Тест GPU
    # ------------------------------------------------------------------

    def _build_gpu_page(self):
        page = self.pages["gpu"]
        ctk.CTkLabel(page, text="3D-тест видеокарты (GPU)", font=ctk.CTkFont(size=20, weight="bold")).pack(
            anchor="w", pady=(0, 10)
        )

        ctrl = self._make_card(page, "Откроет отдельное окно с 3D-нагрузкой GPU (авто-защита при 80 °C)")
        row = ctk.CTkFrame(ctrl, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(2, 12))

        ctk.CTkLabel(row, text="Длительность:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 8))
        self.gpu_dur_var = ctk.StringVar(value="30 сек")
        ctk.CTkOptionMenu(row, values=["15 сек", "30 сек", "60 сек"], variable=self.gpu_dur_var, width=110).pack(
            side="left", padx=(0, 12)
        )

        self.gpu_start_btn = ctk.CTkButton(row, text="Запустить 3D", width=130, command=self._start_gpu_test)
        self.gpu_start_btn.pack(side="left", padx=(0, 8))
        self.gpu_stop_btn = ctk.CTkButton(
            row, text="Стоп", width=110, fg_color="#DC2626", hover_color="#B91C1C", state="disabled", command=self.gpu_tester.stop
        )
        self.gpu_stop_btn.pack(side="left")

        self.gpu_status_lbl = ctk.CTkLabel(ctrl, text="Статус: готов к 3D-тесту", font=ctk.CTkFont(size=14, weight="bold"))
        self.gpu_status_lbl.pack(anchor="w", padx=16, pady=(0, 6))
        self.gpu_bar = ctk.CTkProgressBar(ctrl, height=14)
        self.gpu_bar.pack(fill="x", padx=16, pady=(0, 14))
        self.gpu_bar.set(0.0)

        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 10))
        self.gpu_fps_tile = self._make_stat_tile(tiles, "Текущий FPS")
        self.gpu_avg_tile = self._make_stat_tile(tiles, "Средний FPS")
        self.gpu_temp_tile = self._make_stat_tile(tiles, "Датчик GPU")

    def _start_gpu_test(self):
        duration = int(self.gpu_dur_var.get().split()[0])
        self.gpu_tester.start(duration=duration)

    # ------------------------------------------------------------------
    # Страница 6: Диски (разделы и тест скорости)
    # ------------------------------------------------------------------

    def _build_disk_page(self):
        page = self.pages["disk"]
        top = ctk.CTkFrame(page, fg_color="transparent")
        top.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(top, text="Накопители (SSD / HDD)", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
        ctk.CTkButton(top, text="Обновить", width=110, height=32, command=self._refresh_disks_list).pack(side="right")

        list_card = ctk.CTkFrame(page, corner_radius=10)
        list_card.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(
            list_card, text="Установленные разделы дисков", font=ctk.CTkFont(size=15, weight="bold")
        ).pack(anchor="w", padx=16, pady=(10, 4))
        self.disk_list_box = ctk.CTkScrollableFrame(list_card, height=130, fg_color="transparent")
        self.disk_list_box.pack(fill="x", padx=10, pady=(0, 10))

        ctrl = self._make_card(page, "Тест скорости чтения и записи")
        row = ctk.CTkFrame(ctrl, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(2, 12))

        mounts = [d["mount"] for d in self._disks_info] or ["C:\\"]
        ctk.CTkLabel(row, text="Диск:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 6))
        self.disk_mount_var = ctk.StringVar(value=mounts[0])
        self.disk_mount_menu = ctk.CTkOptionMenu(row, values=mounts, variable=self.disk_mount_var, width=90)
        self.disk_mount_menu.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(row, text="Файл:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 6))
        self.disk_size_var = ctk.StringVar(value="128 МБ")
        ctk.CTkOptionMenu(row, values=["64 МБ", "128 МБ", "256 МБ"], variable=self.disk_size_var, width=100).pack(
            side="left", padx=(0, 12)
        )

        self.disk_start_btn = ctk.CTkButton(row, text="Старт", width=110, command=self._start_disk_test)
        self.disk_start_btn.pack(side="left", padx=(0, 8))
        self.disk_stop_btn = ctk.CTkButton(
            row, text="Стоп", width=100, fg_color="#DC2626", hover_color="#B91C1C", state="disabled", command=self.disk_tester.stop
        )
        self.disk_stop_btn.pack(side="left")

        self.disk_status_lbl = ctk.CTkLabel(ctrl, text="Статус: готов к проверке", font=ctk.CTkFont(size=14, weight="bold"))
        self.disk_status_lbl.pack(anchor="w", padx=16, pady=(0, 6))
        self.disk_bar = ctk.CTkProgressBar(ctrl, height=14)
        self.disk_bar.pack(fill="x", padx=16, pady=(0, 14))
        self.disk_bar.set(0.0)

        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 8))
        self.disk_write_tile = self._make_stat_tile(tiles, "Скорость записи")
        self.disk_read_tile = self._make_stat_tile(tiles, "Скорость чтения")

        self._render_disks_list()

    def _refresh_disks_list(self):
        self._disks_info = get_disks_info()
        mounts = [d["mount"] for d in self._disks_info] or ["C:\\"]
        self.disk_mount_menu.configure(values=mounts)
        if self.disk_mount_var.get() not in mounts:
            self.disk_mount_var.set(mounts[0])
        self._render_disks_list()

    def _render_disks_list(self):
        for child in self.disk_list_box.winfo_children():
            child.destroy()

        if not self._disks_info:
            ctk.CTkLabel(self.disk_list_box, text="Доступные разделы не найдены.", text_color="#94A3B8").pack(anchor="w", padx=8)
            return

        for d in self._disks_info:
            item = ctk.CTkFrame(self.disk_list_box, fg_color="#0F172A", corner_radius=8)
            item.pack(fill="x", padx=4, pady=3)
            info_line = (
                f"{d['mount']} ({d['fstype']}) — свободно {d['free_gb']:.1f} ГБ "
                f"из {d['total_gb']:.1f} ГБ ({d['percent']:.0f}%)"
            )
            ctk.CTkLabel(item, text=info_line, font=ctk.CTkFont(size=12, weight="bold")).pack(
                anchor="w", padx=12, pady=(6, 3)
            )
            bar = ctk.CTkProgressBar(item, height=8, progress_color=_load_color(d["percent"]))
            bar.pack(fill="x", padx=12, pady=(0, 8))
            bar.set(min(1.0, d["percent"] / 100.0))

    def _start_disk_test(self):
        mount = self.disk_mount_var.get()
        size_mb = int(self.disk_size_var.get().split()[0])
        self.disk_tester.start(mount, size_mb=size_mb)

    def _save_report(self):
        """Формирует текстовый отчёт диагностики и сохраняет его в выбранный .txt файл."""
        save_path = filedialog.asksaveasfilename(
            title="Сохранить отчёт диагностики",
            defaultextension=".txt",
            initialfile="PC_Doctor_Отчёт.txt",
            filetypes=[("Текстовый файл", "*.txt"), ("Все файлы", "*.*")],
        )
        if not save_path:
            return

        report_text = build_diagnostic_report(
            self._specs_data,
            self.hw_monitor,
            get_disks_info(),
            self.cpu_tester,
            self.ram_tester,
            self.gpu_tester,
            self.disk_tester,
            self.network_tester,
        )
        try:
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(report_text)
            messagebox.showinfo("PC Doctor", f"Отчёт успешно сохранён:\n{save_path}")
        except OSError as exc:
            messagebox.showerror("PC Doctor", f"Не удалось сохранить файл:\n{exc}")

    # ------------------------------------------------------------------
    # Страница 7: Тест Сети (простой столбиковый график пинга)
    # ------------------------------------------------------------------

    def _build_network_page(self):
        page = self.pages["network"]
        ctk.CTkLabel(page, text="Тест стабильности сети (Ping)", font=ctk.CTkFont(size=20, weight="bold")).pack(
            anchor="w", pady=(0, 8)
        )

        top = ctk.CTkFrame(page, corner_radius=10)
        top.pack(fill="x", pady=(0, 8))

        row1 = ctk.CTkFrame(top, fg_color="transparent")
        row1.pack(fill="x", padx=14, pady=(10, 4))

        ctk.CTkLabel(row1, text="Сервер:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 6))
        dns_names = [name for name, _ip in POPULAR_DNS]
        self.net_var = ctk.StringVar(value=dns_names[0])
        self.net_combo = ctk.CTkComboBox(row1, values=dns_names, variable=self.net_var, width=220)
        self.net_combo.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(row1, text="Режим:", font=ctk.CTkFont(size=13)).pack(side="left", padx=(0, 6))
        self.net_probe_var = ctk.StringVar(value="TCP (точный)")
        self.net_probe_menu = ctk.CTkOptionMenu(
            row1, values=["TCP (точный)", "ICMP (ping.exe)"], variable=self.net_probe_var, width=155
        )
        self.net_probe_menu.pack(side="left")

        row2 = ctk.CTkFrame(top, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=(4, 10))

        self.net_once_btn = ctk.CTkButton(row2, text="Пинг (4 пакета)", width=140, command=self._start_ping_once)
        self.net_once_btn.pack(side="left", padx=(0, 8))

        self.net_mon_btn = ctk.CTkButton(
            row2, text="Мониторинг", width=130, fg_color="#059669", hover_color="#047857", command=self._toggle_net_monitor
        )
        self.net_mon_btn.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            row2, text="Очистить", width=95, fg_color="#334155", hover_color="#475569", command=self._clear_net_chart
        ).pack(side="left")

        # 3 плитки статистики
        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.pack(fill="x", pady=(0, 8))
        self.net_cur_tile = self._make_stat_tile(tiles, "Текущий пинг")
        self.net_avg_tile = self._make_stat_tile(tiles, "Средний (Мин–Макс)")
        self.net_loss_tile = self._make_stat_tile(tiles, "Потери пакетов")

        # Простой столбиковый график задержки на Canvas
        chart_card = ctk.CTkFrame(page, corner_radius=10)
        chart_card.pack(fill="both", expand=True, pady=(0, 8))

        self.net_status_lbl = ctk.CTkLabel(
            chart_card, text="Готов к проверке сети (8.8.8.8)", font=ctk.CTkFont(size=12), text_color="#94A3B8"
        )
        self.net_status_lbl.pack(anchor="w", padx=14, pady=(8, 4))

        self.net_canvas = tk.Canvas(
            chart_card, height=140, bg="#0F172A", highlightthickness=1, highlightbackground="#1E293B"
        )
        self.net_canvas.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        self.net_canvas.bind("<Configure>", lambda _e: self._draw_ping_bars())

        # Компактный журнал ping
        self.net_log = ctk.CTkTextbox(page, height=85, font=("Consolas", 11))
        self.net_log.pack(fill="x")
        self._set_net_log(self.network_tester.last_log)

    def _get_host_input(self):
        raw = self.net_var.get().strip()
        if raw in self._dns_map:
            return self._dns_map[raw]
        if is_valid_host(raw):
            return raw
        self.network_tester.status_text = "Ошибка: введите корректный IP или домен (без пробелов)!"
        return None

    def _get_probe_type(self):
        return "tcp" if self.net_probe_var.get().startswith("TCP") else "icmp"

    def _start_ping_once(self):
        host = self._get_host_input()
        if host:
            self.network_tester.run_once(host, probe_type=self._get_probe_type())

    def _toggle_net_monitor(self):
        if self.network_tester.is_running and self.network_tester.mode == "monitor":
            self.network_tester.stop()
            return
        host = self._get_host_input()
        if host:
            self.network_tester.start_monitor(host, probe_type=self._get_probe_type())

    def _clear_net_chart(self):
        self.network_tester.clear_history()
        self._last_net_count = -1
        self._draw_ping_bars()

    def _set_net_log(self, text):
        self.net_log.configure(state="normal")
        self.net_log.delete("1.0", "end")
        self.net_log.insert("1.0", text)
        self.net_log.configure(state="disabled")

    def _draw_ping_bars(self):
        """Рисует простой столбиковый график задержек (по одному столбику на пакет)."""
        c = self.net_canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w < 80 or h < 50:
            return

        c.delete("all")
        pad_l, pad_r, pad_t, pad_b = 42, 14, 14, 18
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b
        bottom = pad_t + plot_h

        history = self.network_tester.history
        ok_vals = [item["ms"] for item in history if item["ok"] and item["ms"] is not None]
        max_ms = max(20, int(max(ok_vals) * 1.2)) if ok_vals else 50

        # Горизонтальная сетка (0, середина и максимум)
        for frac in (0.0, 0.5, 1.0):
            y = bottom - frac * plot_h
            c.create_line(pad_l, y, pad_l + plot_w, y, fill="#1E293B", dash=(3, 3))
            c.create_text(pad_l - 6, y, text=f"{int(max_ms * frac)}", anchor="e", fill="#64748B", font=("Segoe UI", 9))

        if not history:
            c.create_text(
                pad_l + plot_w / 2, pad_t + plot_h / 2,
                text="Нажмите «Пинг» или «Мониторинг», чтобы увидеть график задержки (мс)",
                fill="#64748B", font=("Segoe UI", 11)
            )
            return

        # Рисуем 30 ячеек под столбики
        slots = self.network_tester.max_history
        step_w = plot_w / slots
        bar_w = max(4, step_w * 0.68)

        for i, item in enumerate(history):
            x1 = pad_l + i * step_w + (step_w - bar_w) / 2
            x2 = x1 + bar_w
            if item["ok"] and item["ms"] is not None:
                ratio = min(1.0, item["ms"] / max_ms)
                bar_h = max(4, ratio * plot_h)
                color = _ping_color(item["ms"], True)
                c.create_rectangle(x1, bottom - bar_h, x2, bottom, fill=color, outline="")
            else:
                # Потерянный пакет отмечаем низким красным столбиком и крестиком
                c.create_rectangle(x1, bottom - 6, x2, bottom, fill="#EF4444", outline="")
                c.create_text((x1 + x2) / 2, bottom - 14, text="✕", fill="#EF4444", font=("Segoe UI", 9, "bold"))

    # ------------------------------------------------------------------
    # Единый цикл обновления экрана (раз в 250 мс) и закрытие окна
    # ------------------------------------------------------------------

    def _refresh_ui(self):
        """Читает текущие значения из модулей и обновляет интерфейс."""
        if self._is_closing:
            return

        # 1. Обновляем вкладку Мониторинг
        cpu_p = self.hw_monitor.cpu_percent
        cpu_c = _load_color(cpu_p)
        self.mon_cpu_lbl.configure(text=f"{cpu_p:.1f} %", text_color=cpu_c)
        self.mon_cpu_bar.configure(progress_color=cpu_c)
        self.mon_cpu_bar.set(min(1.0, cpu_p / 100.0))
        freq_txt = f"Частота: {self.hw_monitor.cpu_freq_mhz:.0f} МГц" if self.hw_monitor.cpu_freq_mhz else "Частота: —"
        self.mon_cpu_sub.configure(text=freq_txt)

        ram_p = self.hw_monitor.ram_percent
        ram_c = _load_color(ram_p)
        self.mon_ram_lbl.configure(
            text=f"{self.hw_monitor.ram_used_gb:.1f} / {self.hw_monitor.ram_total_gb:.1f} ГБ ({ram_p:.1f} %)",
            text_color=ram_c,
        )
        self.mon_ram_bar.configure(progress_color=ram_c)
        self.mon_ram_bar.set(min(1.0, ram_p / 100.0))

        gpu = self.hw_monitor.gpu_stats
        if gpu:
            gp = gpu["load_percent"]
            gc = _load_color(gp)
            self.mon_gpu_lbl.configure(
                text=f"{gp:.0f} %  •  Температура: {gpu['temp_c']:.0f} °C", text_color=gc
            )
            self.mon_gpu_bar.configure(progress_color=gc)
            self.mon_gpu_bar.set(min(1.0, gp / 100.0))
            self.mon_gpu_sub.configure(
                text=f"{gpu['name']}  •  Память: {gpu['vram_used_mb']:.0f} / {gpu['vram_total_mb']:.0f} МБ"
            )
        else:
            self.mon_gpu_lbl.configure(text="Датчики GPU недоступны", text_color="#94A3B8")
            self.mon_gpu_bar.set(0.0)

        self.mon_net_tile.configure(
            text=f"↓ {_fmt_rate(self.hw_monitor.net_down_bps)}  •  ↑ {_fmt_rate(self.hw_monitor.net_up_bps)}"
        )
        self.mon_disk_tile.configure(
            text=f"Чт: {self.hw_monitor.disk_read_mb_s:.1f}  •  Зп: {self.hw_monitor.disk_write_mb_s:.1f} МБ/с"
        )

        # 2. Заполняем вкладку «О системе», как только данные готовы
        if self._specs_data is not None and not self._specs_applied:
            for key, lbl in self.specs_labels.items():
                lbl.configure(text=self._specs_data.get(key, "—"))
            self._specs_applied = True

        # 3. Обновляем страницу Тест CPU
        ct = self.cpu_tester
        self.cpu_start_btn.configure(state="disabled" if ct.is_running else "normal")
        self.cpu_stop_btn.configure(state="normal" if ct.is_running else "disabled")
        self.cpu_status_lbl.configure(text=f"{ct.status_text}  ({ct.elapsed:.1f} / {ct.duration} сек)")
        self.cpu_bar.set(min(1.0, ct.elapsed / max(1, ct.duration)))
        self.cpu_score_tile.configure(text=f"{ct.score:,}".replace(",", " "))
        self.cpu_err_tile.configure(text=str(ct.errors), text_color="#22C55E" if ct.errors == 0 else "#EF4444")
        self.cpu_load_tile.configure(text=f"{cpu_p:.1f} %", text_color=cpu_c)

        # 4. Обновляем страницу Тест RAM
        rt = self.ram_tester
        self.ram_start_btn.configure(state="disabled" if rt.is_running else "normal")
        self.ram_stop_btn.configure(state="normal" if rt.is_running else "disabled")
        self.ram_status_lbl.configure(text=f"{rt.status_text}  ({rt.current_stage})")
        self.ram_bar.set(min(1.0, rt.elapsed / max(1, rt.duration)))
        self.ram_speed_tile.configure(text=f"{rt.speed_mb_s:.0f} МБ/с" if rt.speed_mb_s > 0 else "—")
        self.ram_passes_tile.configure(text=str(rt.passes))
        self.ram_err_tile.configure(text=str(rt.errors), text_color="#22C55E" if rt.errors == 0 else "#EF4444")

        # 5. Обновляем страницу Тест GPU
        gt = self.gpu_tester
        self.gpu_start_btn.configure(state="disabled" if gt.is_running else "normal")
        self.gpu_stop_btn.configure(state="normal" if gt.is_running else "disabled")
        self.gpu_status_lbl.configure(text=f"{gt.status_text}  ({gt.elapsed:.1f} / {gt.duration} сек)")
        self.gpu_bar.set(min(1.0, gt.elapsed / max(1, gt.duration)))
        self.gpu_fps_tile.configure(text=f"{gt.fps:.1f}" if gt.fps > 0 else "—")
        self.gpu_avg_tile.configure(text=f"{gt.avg_fps:.1f}" if gt.avg_fps > 0 else "—")
        if gpu:
            self.gpu_temp_tile.configure(
                text=f"{gpu['temp_c']:.0f} °C ({gpu['load_percent']:.0f}%)",
                text_color=_load_color(gpu["load_percent"]),
            )
        else:
            self.gpu_temp_tile.configure(text=gt.mode_name)

        # 6. Обновляем страницу Диски
        dt = self.disk_tester
        self.disk_start_btn.configure(state="disabled" if dt.is_running else "normal")
        self.disk_stop_btn.configure(state="normal" if dt.is_running else "disabled")
        self.disk_status_lbl.configure(text=f"{dt.status_text}  ({dt.stage})")
        self.disk_bar.set(dt.progress)
        self.disk_write_tile.configure(text=f"{dt.write_speed:.0f} МБ/с" if dt.write_speed > 0 else "—")
        self.disk_read_tile.configure(text=f"{dt.read_speed:.0f} МБ/с" if dt.read_speed > 0 else "—")

        # 7. Обновляем страницу Тест Сети
        nt = self.network_tester
        if nt.is_running and nt.mode == "monitor":
            self.net_combo.configure(state="disabled")
            self.net_probe_menu.configure(state="disabled")
            self.net_once_btn.configure(state="disabled")
            self.net_mon_btn.configure(state="normal", text="Стоп", fg_color="#DC2626", hover_color="#B91C1C")
        elif nt.is_running:
            self.net_combo.configure(state="disabled")
            self.net_probe_menu.configure(state="disabled")
            self.net_once_btn.configure(state="disabled")
            self.net_mon_btn.configure(state="disabled")
        else:
            self.net_combo.configure(state="normal")
            self.net_probe_menu.configure(state="normal")
            self.net_once_btn.configure(state="normal")
            self.net_mon_btn.configure(state="normal", text="Мониторинг", fg_color="#059669", hover_color="#047857")

        self.net_status_lbl.configure(text=nt.status_text)
        if nt.update_counter != self._last_net_count:
            self._last_net_count = nt.update_counter
            self._draw_ping_bars()
            self._set_net_log(nt.last_log)

            stats = nt.get_stats()
            if stats:
                last = stats["last"]
                self.net_cur_tile.configure(
                    text=_fmt_ms(last["ms"], last["sub"]) if last["ok"] else "Потеря",
                    text_color=_ping_color(last["ms"], last["ok"]),
                )
                if stats["avg"] is not None:
                    avg_s = _fmt_ms(stats["avg"], stats["all_sub"])
                    min_v, max_v = stats["min"], stats["max"]
                    min_s = "<1" if stats["all_sub"] else (f"{min_v:.1f}" if min_v < 10.0 else f"{int(round(min_v))}")
                    max_s = "<1" if stats["all_sub"] else (f"{max_v:.1f}" if max_v < 10.0 else f"{int(round(max_v))}")
                    self.net_avg_tile.configure(text=f"{avg_s} ({min_s}–{max_s})")
                else:
                    self.net_avg_tile.configure(text="Нет ответа")
                loss_c = "#22C55E" if stats["loss_pct"] == 0 else "#EF4444"
                self.net_loss_tile.configure(text=f"{stats['loss_pct']} %", text_color=loss_c)
            else:
                self.net_cur_tile.configure(text="—", text_color="#38BDF8")
                self.net_avg_tile.configure(text="—")
                self.net_loss_tile.configure(text="—", text_color="#38BDF8")

        self._after_id = self.after(250, self._refresh_ui)

    def cleanup(self):
        """Останавливает все потоки и дочерние процессы при выходе."""
        if self._is_closing:
            return
        self._is_closing = True
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        self.hw_monitor.stop()
        self.cpu_tester.stop()
        self.ram_tester.stop()
        self.gpu_tester.stop()
        self.disk_tester.stop()
        self.network_tester.stop()

    def on_closing(self):
        """Обработчик нажатия на крестик закрытия окна."""
        self.cleanup()
        self.destroy()
