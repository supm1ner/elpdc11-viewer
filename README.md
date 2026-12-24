# Фокус · Epson ELPDC11

Локальный просмотрщик для USB-документ-камеры Epson ELPDC11 для уроков и демонстрации опытов.

| Версия | Как запустить | Технологии |
| --- | --- | --- |
| Windows 10/11 x64 | [Релиз](https://github.com/supm1ner/elpdc11-viewer/releases/tag/v0.1.0-windows) | [Tauri 2 · Vue · DirectShow](tauri-viewer) |
| Windows XP SP3 / Windows 7 SP1 | [Legacy (экспериментальная)](https://github.com/supm1ner/elpdc11-viewer/releases/tag/v0.1.0-legacy) | Win32 · DirectShow · x86 |
| Linux | `python3 elpdc11_viewer.py` | Python · GTK3 · V4L2 |

## Подключение
Подключите USB Type-B, включите питание камеры и выставьте **Function → USB Mode → Application**. Закройте другие программы захвата. Запустите просмотр только после выбора устройства.

В современном приложении есть осветление, контраст, стоп-кадр, поворот, полноэкранный режим и снимки PNG. Если подсветка приводит к затемнению, проверьте доступность ручной экспозиции; программная коррекция не восстанавливает детали, потерянные при съёмке.

Реальная ELPDC11 и гостевые XP/7 ещё не проверены. Windows-сборки не подписаны, используйте предварительные версии для тестирования.

[Подробности исследования драйвера](REVERSE_ENGINEERING.md) · [Релизы](https://github.com/supm1ner/elpdc11-viewer/releases)
