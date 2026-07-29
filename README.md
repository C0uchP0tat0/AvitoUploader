# AvitoUploader

Turistore → Avito: загрузка каталога InSales (CSV/XLSX), маппинг категорий, формирование XML-фида автозагрузки и выгрузка объявлений продавца.

## Запуск GUI (разработка)

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
python run_gui.py
```

Настройки API и адреса/телефона фида хранятся в `data/avito_gui_settings.json` (создаётся из GUI, в git не попадает).

## Сборка Windows

```bat
packaging\build_windows.bat
```

Подробнее: [packaging/README_WINDOWS.md](packaging/README_WINDOWS.md).

Перед сборкой нужна папка `data/` с таксономией Avito (`avito_categories_flat.json`, `avito_fields_*.json`, …).

## Структура

- `app/gui/` — десктопное приложение
- `app/avito_feed_converter.py` — конвертер в XML Avito
- `packaging/` — PyInstaller / скрипты сборки
- `assets/icon.ico` — иконка приложения
