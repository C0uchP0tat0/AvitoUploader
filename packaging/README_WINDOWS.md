# Сборка под Windows

## Требования
- Windows 10/11
- Python **3.11** (x64) с галочкой «Add to PATH»
- Папка `data\` с таксономией Avito (`avito_categories_flat.json`, `avito_fields_*.json`, …)

## Сборка одной командой

```bat
packaging\build_windows.bat
```

или PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\packaging\build_windows.ps1
```

Скрипт:
1. создаёт `.venv`
2. ставит зависимости из `requirements.txt`
3. при необходимости генерирует `assets\icon.ico`
4. собирает `dist\TuristoreAvito\TuristoreAvito.exe` (onedir)

## Раздача
Архивируйте **всю** папку `dist\TuristoreAvito\` (рядом с exe лежат `_internal`, `data` в bundle и рабочие `data`/`output`).

## Иконка
Пересоздать:

```bat
.venv\Scripts\python scripts\create_icon.py
```

Файлы: `assets\icon.ico`, `assets\icon.png`.
