"""
Модуль 3D стресс-теста видеокарты (GPU) для проекта PC Doctor.

Запускает отдельное окно (в дочернем процессе) с помощью pygame и moderngl,
отрисовывая шейдерную нагрузку на каждом пикселе и замеряя реальный FPS.
Если OpenGL 3.3 недоступен (например, на старом школьном ПК), переключается на 2D Pygame.
"""

import array
import math
import multiprocessing
import os
import queue
import threading
import time

from hardware_info import get_nvidia_gpu_stats

MAX_SAFE_GPU_TEMP_C = 80.0  # Порог авто-защиты от перегрева видеокарты

VERTEX_SHADER = """
#version 330
in vec2 in_vert;
out vec2 uv;
void main() {
    uv = in_vert * 0.5 + 0.5;
    gl_Position = vec4(in_vert, 0.0, 1.0);
}
"""

FRAGMENT_SHADER = """
#version 330
in vec2 uv;
out vec4 fragColor;
uniform float u_time;
void main() {
    float sum = 0.0;
    // Цикл математических вычислений для каждого пикселя создаёт реальную нагрузку на GPU
    for (int i = 0; i < 2800; i++) {
        sum += sin(uv.x * 12.0 + u_time + i * 0.08) * cos(uv.y * 12.0 - u_time);
    }
    float val = 0.5 + 0.5 * sin(sum * 0.05);
    fragColor = vec4(val * 0.85, 0.35 + 0.4 * val, 1.0 - val * 0.7, 1.0);
}
"""


def _run_opengl_loop(pygame, stop_event, stats_queue):
    """Запускает нагрузку на видеокарту через шейдер OpenGL (ModernGL)."""
    import moderngl

    pygame.display.set_mode((800, 600), pygame.OPENGL | pygame.DOUBLEBUF)
    pygame.display.set_caption("PC Doctor — 3D Тест GPU (OpenGL)")

    ctx = moderngl.create_context()
    renderer = ctx.info.get("GL_RENDERER", "OpenGL GPU")
    program = ctx.program(vertex_shader=VERTEX_SHADER, fragment_shader=FRAGMENT_SHADER)
    vbo = ctx.buffer(array.array("f", [-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0]))
    vao = ctx.simple_vertex_array(program, vbo, "in_vert")

    total_frames = 0
    fps_frames = 0
    fps_start = time.monotonic()
    t0 = fps_start

    while not stop_event.is_set():
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                stats_queue.put({"closed_by_user": True})
                return

        program["u_time"].value = time.monotonic() - t0
        ctx.clear(0.05, 0.08, 0.15)
        vao.render(moderngl.TRIANGLE_STRIP)
        ctx.finish()
        pygame.display.flip()

        total_frames += 1
        fps_frames += 1
        now = time.monotonic()
        if now - fps_start >= 0.5:
            fps = fps_frames / (now - fps_start)
            stats_queue.put(
                {
                    "fps": fps,
                    "frames": total_frames,
                    "mode": "OpenGL 3D (ModernGL)",
                    "renderer": renderer,
                }
            )
            fps_frames = 0
            fps_start = now


def _run_pygame_2d_fallback(pygame, stop_event, stats_queue):
    """Запасной 2D-режим на случай, если драйвер ПК не поддерживает OpenGL 3.3."""
    screen = pygame.display.set_mode((640, 480))
    pygame.display.set_caption("PC Doctor — Тест GPU (2D Режим)")

    total_frames = 0
    fps_frames = 0
    fps_start = time.monotonic()
    t0 = fps_start

    while not stop_event.is_set():
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                stats_queue.put({"closed_by_user": True})
                return

        t = time.monotonic() - t0
        screen.fill((15, 23, 42))
        for i in range(120):
            x = int(320 + math.sin(t * 2.0 + i * 0.25) * 260)
            y = int(240 + math.cos(t * 1.7 + i * 0.31) * 190)
            color = ((i * 19) % 255, 140, 255 - (i * 11) % 200)
            pygame.draw.circle(screen, color, (x, y), 18)

        pygame.display.flip()
        total_frames += 1
        fps_frames += 1
        now = time.monotonic()
        if now - fps_start >= 0.5:
            fps = fps_frames / (now - fps_start)
            stats_queue.put(
                {
                    "fps": fps,
                    "frames": total_frames,
                    "mode": "2D Графика (Pygame)",
                    "renderer": "Pygame Software/2D",
                }
            )
            fps_frames = 0
            fps_start = now


def gpu_worker(stop_event, stats_queue):
    """Точка входа дочернего процесса теста GPU."""
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    import pygame

    pygame.init()
    try:
        try:
            _run_opengl_loop(pygame, stop_event, stats_queue)
        except Exception:
            if not stop_event.is_set():
                _run_pygame_2d_fallback(pygame, stop_event, stats_queue)
    finally:
        pygame.quit()


class GpuTester:
    """Управляет запуском и безопасной остановкой 3D-теста видеокарты."""

    def __init__(self):
        self.is_running = False
        self.duration = 30
        self.elapsed = 0.0
        self.fps = 0.0
        self.avg_fps = 0.0
        self.frames = 0
        self.mode_name = "—"
        self.renderer_name = "—"
        self.status_text = "Готов к 3D-тесту"

        self._stop_event = None
        self._stats_queue = None
        self._process = None
        self._thread = None
        self._fps_samples = []

    def start(self, duration=30):
        """Открывает окно 3D-нагрузки видеокарты на заданное время."""
        if self.is_running:
            return False

        self.is_running = True
        self.duration = duration
        self.elapsed = 0.0
        self.fps = 0.0
        self.avg_fps = 0.0
        self.frames = 0
        self.mode_name = "Запуск..."
        self.status_text = "Открытие 3D-окна нагрузки GPU..."
        self._fps_samples = []

        self._stop_event = multiprocessing.Event()
        self._stats_queue = multiprocessing.Queue()
        self._process = multiprocessing.Process(
            target=gpu_worker,
            args=(self._stop_event, self._stats_queue),
            daemon=True,
        )
        self._process.start()

        self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()
        return True

    def _monitor_loop(self):
        """Следит за временем теста, температурой (авто-защита) и FPS процесса GPU."""
        start_time = time.monotonic()
        last_temp_check = start_time
        closed_by_user = False
        overheat_stop = False

        while not self._stop_event.is_set():
            now = time.monotonic()
            self.elapsed = now - start_time

            if self._read_stats():
                closed_by_user = True
                self._stop_event.set()
                break

            # Раз в секунду проверяем температуру GPU NVIDIA для защиты от перегрева
            if now - last_temp_check >= 1.0:
                last_temp_check = now
                nv = get_nvidia_gpu_stats()
                if nv and nv["temp_c"] >= MAX_SAFE_GPU_TEMP_C:
                    overheat_stop = True
                    self._stop_event.set()
                    break

            if self.elapsed >= self.duration:
                self.elapsed = float(self.duration)
                self._stop_event.set()
                break

            if self._process is not None and not self._process.is_alive():
                break

            time.sleep(0.1)

        self._cleanup_process()
        self._read_stats()

        if overheat_stop:
            self.status_text = f"Авто-защита: температура GPU достигла {MAX_SAFE_GPU_TEMP_C:.0f} °C!"
        elif closed_by_user:
            self.status_text = "Окно 3D-теста закрыто пользователем"
        elif self.elapsed < self.duration and self._stop_event.is_set():
            self.status_text = f"Тест GPU остановлен ({self.elapsed:.1f} из {self.duration} сек)"
        else:
            self.status_text = f"Тест GPU завершён! Средний FPS: {self.avg_fps:.1f}"

        self.is_running = False

    def _read_stats(self):
        """Считывает FPS и кадры из очереди. Возвращает True, если окно закрыто вручную."""
        if self._stats_queue is None:
            return False
        closed = False
        while True:
            try:
                data = self._stats_queue.get_nowait()
                if data.get("closed_by_user"):
                    closed = True
                    continue
                self.fps = data["fps"]
                self.frames = data["frames"]
                self.mode_name = data["mode"]
                self.renderer_name = data["renderer"]
                self._fps_samples.append(self.fps)
                self.avg_fps = sum(self._fps_samples) / len(self._fps_samples)
                self.status_text = f"Идёт 3D-тест ({self.mode_name})..."
            except queue.Empty:
                break
        return closed

    def _cleanup_process(self):
        """Надёжно закрывает процесс окна 3D-теста."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._process is not None:
            self._process.join(timeout=0.3)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(timeout=0.5)
            if self._process.is_alive():
                self._process.kill()
                self._process.join(timeout=0.5)
            self._process = None

    def stop(self):
        """Принудительно останавливает тест видеокарты."""
        if not self.is_running and self._process is None:
            return
        if self._stop_event is not None:
            self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=2.0)
        self._cleanup_process()
        self.is_running = False
