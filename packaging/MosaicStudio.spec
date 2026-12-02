# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for Mosaic Studio (--onedir / console=False).
アニメ・イラスト向けモデル（配布フォルダの models/ に別途配置）と
実写向けモデル (NudeNet の 320n.onnx) を両方利用できる状態でパッケージ化します。
"""

import os
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

project_root = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = []
datas += collect_data_files("nudenet")
datas += collect_data_files("onnxruntime")

binaries = []
binaries += collect_dynamic_libs("onnxruntime")

hiddenimports = [
    "onnxruntime.capi._pybind_state",
    "nudenet",
    "nudenet.nudenet",
]

excludes = [
    "pytest",
    "pytestqt",
    "PIL",
    "tkinter",
    "matplotlib",
    "scipy",
    "IPython",
    "unittest",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtSql",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtTest",
]

a = Analysis(
    [os.path.join(project_root, "main.py")],
    pathex=[project_root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MosaicStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MosaicStudio",
)
