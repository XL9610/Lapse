# PyInstaller recipe of the installed copy (INS-R2): one folder, two programs from one analysis.
# Run by tools/build_installer.py.
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

from lapse import __version__

ROOT = Path(SPECPATH).parents[1]
ICON = str(ROOT / "lapse" / "lapse.ico")
NUMBERS = tuple(int(part) for part in __version__.split(".")) + (0,)
WORDS = {
    "FileDescription": "Lapse",  # the name Task Manager shows
    "ProductName": "Lapse",
    "ProductVersion": __version__,
    "FileVersion": __version__,
    "LegalCopyright": "MIT License",
}
VERSION = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[
        StringFileInfo([StringTable("040904B0", [StringStruct(*word) for word in WORDS.items()])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

a = Analysis(
    [str(ROOT / "tools" / "installer" / "launch.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "lapse" / "web"), "lapse/web"),
        (str(ROOT / "lapse" / "lang"), "lapse/lang"),
        (ICON, "lapse"),
    ],
    # The Qt modules that nothing imports: with them come all QML plugins (3D, charts, keyboard),
    # 200 MB. Their DLLs that Qt WebEngine links to are still collected. The last three belong to
    # the build, not to Lapse.
    excludes=[
        "PySide6.QtOpenGL",
        "PySide6.QtPositioning",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "_distutils_hack",
        "packaging",
        "setuptools",
    ],
)
# A plugin that Lapse does not use and that is GPL-only, unlike the rest of Qt here.
a.binaries = [entry for entry in a.binaries if "virtualkeyboard" not in entry[0].lower()]
# Resources only a debug build of Qt WebEngine reads (80 MB).
a.datas = [entry for entry in a.datas if ".debug." not in entry[0]]
pyz = PYZ(a.pure)
programs = [
    EXE(
        pyz,
        a.scripts,
        name=name,
        icon=ICON,
        version=VERSION,
        console=console,
        exclude_binaries=True,
        upx=False,
    )
    for name, console in (("Lapse", False), ("lapse-cli", True))
]
COLLECT(*programs, a.binaries, a.datas, name="Lapse", upx=False)
