# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: Turistore → Avito GUI (Windows onedir)."""
from __future__ import annotations

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

SPECDIR = Path(SPEC).resolve().parent
ROOT = SPECDIR.parent

block_cipher = None

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "data"), "data"),
]

hiddenimports = [
    "PIL",
    "PIL._tkinter_finder",
    "openpyxl",
    "pandas",
    "bs4",
    "dotenv",
    "httpx",
    "certifi",
    "curl_cffi",
    "zendriver",
    "grapheme",
    "captcha_recognizer",
    "cv2",
    "onnxruntime",
    "mss",
    "numpy",
    "app.gui.desktop_app",
    "app.gui.theme",
    "app.gui.settings_store",
    "app.gui.mapping_store",
    "app.gui.category_assist",
    "app.gui.avito_automap",
    "app.gui.products",
    "app.gui.geetest_solver",
    "app.paths",
    "app.avito_feed_converter",
    "app.avito_api_client",
    "app.avito_oauth",
]

binaries: list = []
tmp_ret = collect_all("captcha_recognizer")
datas += tmp_ret[0]
binaries += tmp_ret[1]
hiddenimports += tmp_ret[2]

try:
    datas += collect_data_files("certifi")
except Exception:
    pass

a = Analysis(
    [str(ROOT / "run_gui.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(SPECDIR / "runtime_hook_paths.py")],
    excludes=[
        "matplotlib",
        "scipy",
        "IPython",
        "notebook",
        "pytest",
        "customtkinter",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TuristoreAvito",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "icon.ico"),
    version=str(SPECDIR / "version_info.txt") if (SPECDIR / "version_info.txt").exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="TuristoreAvito",
)
