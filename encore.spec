# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from runpy import run_path
from sys import platform


root = Path(SPECPATH)
release = run_path(str(root / "encore" / "__init__.py"))
exe_name = release["WINDOWS_EXE_NAME"]
version = release["__version__"]
version_resource = None
if platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct,
        VSVersionInfo,
    )

    version_tuple = (*map(int, version.split(".")), 0)
    version_resource = VSVersionInfo(
        ffi=FixedFileInfo(filevers=version_tuple, prodvers=version_tuple),
        kids=[
            StringFileInfo([StringTable("041604B0", [
                StringStruct("ProductName", "Encore"),
                StringStruct("FileDescription", "Encore — gravador de macros"),
                StringStruct("FileVersion", version),
                StringStruct("ProductVersion", version),
                StringStruct("OriginalFilename", exe_name),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0416, 1200])]),
        ],
    )

a = Analysis(
    [str(root / "encore" / "__main__.py")],
    pathex=[str(root)],
    binaries=[],
    datas=[(str(root / "encore" / "ui" / "assets"), "encore/ui/assets")],
    hiddenimports=[
        "pynput.keyboard._win32",
        "pynput.mouse._win32",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        f"PySide6.{module}" for module in (
            "QtNetwork", "QtOpenGL", "QtOpenGLWidgets", "QtPdf", "QtQml",
            "QtQuick", "QtQuickControls2", "QtQuickWidgets", "QtTest", "QtVirtualKeyboard",
        )
    ],
    noarchive=False,
    optimize=0,
)

if platform == "win32":
    # Fusion e PNG são internos ao QtWidgets e ao QtGui, respectivamente.
    qt_plugins = {"qwindows.dll", "qsvgicon.dll", "qico.dll", "qsvg.dll"}
    qt_dlls = {"qt6core.dll", "qt6gui.dll", "qt6svg.dll", "qt6widgets.dll"}

    # QtWidgets usa raster. O fallback OpenGL e o TUIO (que traz QtNetwork) não são usados.
    def keep_binary(dest):
        path = Path(dest.lower())
        if path.parts[0] != "pyside6":
            return True
        if "plugins" in path.parts:
            return path.name in qt_plugins
        if path.name.startswith("qt6") and path.suffix == ".dll":
            return path.name in qt_dlls
        return path.name != "opengl32sw.dll"

    a.binaries = [entry for entry in a.binaries if keep_binary(entry[0])]
    # prepare() carrega qtbase com o locale fixo pt_BR.
    a.datas = [
        (dest, src, kind) for dest, src, kind in a.datas
        if not (Path(dest).parts[0].lower() == "pyside6"
                and "translations" in Path(dest).parts
                and Path(dest).suffix.lower() == ".qm"
                and Path(dest).name != "qtbase_pt_BR.qm")
    ]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=Path(exe_name).stem if platform == "win32" else "Encore",
    version=version_resource,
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
    icon=str(root / "encore" / "ui" / "assets" / "encore.ico"),
)
