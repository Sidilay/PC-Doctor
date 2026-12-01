"""
Главный файл запуска приложения «PC Doctor».
"""

import multiprocessing


def main():
    from ui import PCDoctorApp

    app = PCDoctorApp()
    try:
        app.mainloop()
    finally:
        # Гарантируем завершение всех дочерних процессов (CPU и GPU тестов)
        app.cleanup()


if __name__ == "__main__":
    # Обязательно для корректной работы multiprocessing на Windows (и в .exe)
    multiprocessing.freeze_support()
    main()
