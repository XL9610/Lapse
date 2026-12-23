"""Build the Windows installer (spec/20-installer.md) with one command:

    uv run --locked --no-dev --group build python tools/build_installer.py

It packs Lapse with PyInstaller (`tools/installer/lapse.spec`), adds ffmpeg and every licence text,
checks the result and compiles `tools/installer/lapse.iss` with Inno Setup. Nothing has to be
installed first: ffmpeg, its sources and the Inno Setup compiler are downloaded and checked against
the SHA-256 sums below. Work files go to `build/installer/`, the results to `dist/` (neither is in
git). Publish the two files in `dist/` together: the second holds the ffmpeg sources the GPL asks
for. The release workflow gives the version tag as the argument: another version than the one in
`lapse/__init__.py` ends the build at once (INS-R12).
"""

import ast
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.request
import zipfile
from importlib import metadata
from pathlib import Path
from typing import NamedTuple

from lapse import __version__, guard

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "build" / "installer"
DIST = ROOT / "dist"
HERE = ROOT / "tools" / "installer"
NOTICES = ROOT / "THIRD-PARTY-NOTICES.md"
# What the export writes now (EXP-R5) and what is planned for it (spec 00 §2).
ENCODERS = ("libx264", "libx265", "prores_ks")
# The Qt modules offered only under the GPL or a commercial licence; Lapse uses Qt under the LGPL.
# From https://doc.qt.io/qt-6/licensing.html, and the pages of Qt Charts and Qt Data Visualization.
QT_GPL_ONLY = re.compile(
    "canvaspainter|charts|coap|datavisualization|graphs|grpc|httpserver|lottie|mqtt|networkauth"
    "|qmlcompiler|quick3d|quicktimeline|virtualkeyboard|waylandcompositor",
    re.IGNORECASE,
)
NOT_ON_WINDOWS = {"httpx2-jsfetch"}
LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice|authors)", re.IGNORECASE)


class Download(NamedTuple):
    url: str
    sha256: str

    @property
    def path(self) -> Path:
        return WORK / "downloads" / self.url.rsplit("/", 1)[1]


INNO_SETUP = Download(
    "https://api.nuget.org/v3-flatcontainer/tools.innosetup/7.1.1/tools.innosetup.7.1.1.nupkg",
    "116cc1548c861f2f9bb9aef9b3017ed834e49804b6435853a8b6ba2e8f76ba67",
)
FFMPEG_VERSION = "9.1-essentials_build-www.gyan.dev"
FFMPEG = Download(
    "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
    "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
)
# The commits the README of that build names.
SOURCES = (
    Download(
        "https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz",
        "1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433",
    ),
    Download(
        "https://code.videolan.org/videolan/x264/-/archive/0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee"
        "/x264-0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee.tar.gz",
        "d0967a1348c85dfde363bb52610403be898171493100561efa0dd05d5fd1ae50",
    ),
    Download(
        "https://github.com/Multicorewareinc/x265/archive/0aa4121746654e88564d0dfa16143f60ad6eabff"
        "/x265-0aa4121746654e88564d0dfa16143f60ad6eabff.tar.gz",
        "9cedb0f96543d44857e9a92a221fc8906b9cc8a335a19d7eb19d5127993c78ac",
    ),
)

SOURCE_NOTE = """ffmpeg in this folder's ../../ffmpeg/ffmpeg.exe

Lapse starts it as a separate program. It is the unchanged build
  version   {version}
  from      {url}
  SHA-256   {sha256} (the archive)
            {exe_sha256} (ffmpeg.exe)
and is under the GNU General Public License, version 3 or later (LICENSE in this folder).
README.txt in this folder lists every library in it and its version.

Source code
The sources of ffmpeg, x264 and x265 for this exact build are in the file {bundle},
next to the installer on https://github.com/XL9610/Lapse/releases. They come from
{sources}

{configuration}
"""


def fetch(item: Download) -> Path:
    """The downloaded file; anything other than the expected bytes ends the build."""
    if not item.path.is_file():
        print("downloading", item.url)
        with urllib.request.urlopen(item.url, timeout=60) as reply:
            data = reply.read()
        found = hashlib.sha256(data).hexdigest()
        if found != item.sha256:
            sys.exit(f"{item.url}: SHA-256 is {found}, expected {item.sha256}")
        guard.make_dir(item.path.parent, parents=True, exist_ok=True)
        guard.write_bytes(item.path, data)
    if hashlib.sha256(item.path.read_bytes()).hexdigest() != item.sha256:
        sys.exit(f"{item.path} is not the expected file: delete it and run again")
    return item.path


def put(target: Path, data: bytes) -> None:
    guard.make_dir(target.parent, parents=True, exist_ok=True)
    guard.write_bytes(target, data)


def listed_packages(notices: str) -> list[str]:
    """The Python packages of section 1 of THIRD-PARTY-NOTICES.md that go into the installer."""
    section = notices.split("## 1.")[1].split("## 2.")[0]
    names = re.findall(r"^\| ([a-z0-9][a-z0-9-]*) \|", section, flags=re.MULTILINE)
    return [name for name in names if name not in NOT_ON_WINDOWS]


def required_texts(notices: str) -> list[str]:
    """Glob patterns, from the program folder, of every text section 4 of the notices asks for."""
    web = set(re.findall(r"`(lapse/web/[^`*]*LICENSE[^`*]*)`", notices))
    return [
        "LICENSE",
        "THIRD-PARTY-NOTICES.md",
        *(f"licenses/python-packages/{name}/**/*" for name in listed_packages(notices)),
        "licenses/python-packages/rawpy/LICENSE.LibRaw",
        "licenses/Python/LICENSE.txt",
        "licenses/PyInstaller/COPYING.txt",
        "licenses/InnoSetup/license.txt",
        "licenses/Qt/LGPL-3.0.txt",
        "licenses/Qt/GPL-3.0.txt",
        "licenses/Qt/Qt-third-party.txt",
        "licenses/ffmpeg/LICENSE",
        "licenses/ffmpeg/README.txt",
        "licenses/ffmpeg/SOURCE.txt",
        *(f"_internal/{path}" for path in sorted(web)),
    ]


def missing_texts(program: Path, notices: str) -> list[str]:
    """The patterns of `required_texts` for which `program` has no file with content (INS-R6)."""
    return [
        pattern
        for pattern in required_texts(notices)
        if not any(path.is_file() and path.stat().st_size for path in program.glob(pattern))
    ]


def unlisted_packages(modules: set[str], notices: str) -> set[str]:
    """Packages of the top-level `modules` that the notices do not name."""
    owners = metadata.packages_distributions()
    found = {owner.lower().replace("_", "-") for name in modules for owner in owners.get(name, ())}
    return found - set(listed_packages(notices)) - {"lapse"}


def from_elsewhere(packed: list[tuple[str, str, str]], roots: tuple[Path, ...]) -> list[str]:
    """The sources of `packed` files (name, source, kind) that are under none of `roots`."""
    return [
        source
        for _, source, _ in packed
        if not any(Path(source).resolve().is_relative_to(root.resolve()) for root in roots)
    ]


def gpl_only_qt(packed: list[tuple[str, str, str]]) -> list[str]:
    """The names of the `packed` files (name, source, kind) that belong to a GPL-only Qt module."""
    return [
        name for name, _, _ in packed if name.startswith("PySide6") and QT_GPL_ONLY.search(name)
    ]


def pack() -> Path:
    """Run PyInstaller and return the program folder."""
    work, out = WORK / "pyinstaller", WORK / "program"
    # PyInstaller packs DLLs it finds on PATH: without this, those of any other program installed
    # on the building machine (OpenSSL of Git, for one).
    windows = os.environ["SystemRoot"]
    os.environ["PATH"] = os.pathsep.join([rf"{windows}\System32", windows])
    # its cache, which --clean empties, would otherwise be one for all projects of the user
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(WORK / "cache")
    from PyInstaller.__main__ import run

    run(
        [
            "--noconfirm",
            "--clean",
            f"--workpath={work}",
            f"--distpath={out}",
            str(HERE / "lapse.spec"),
        ]
    )
    # its lists of what it packed are Python literals, with entries (name, source, kind)
    modules = ast.literal_eval((work / "lapse" / "PYZ-00.toc").read_text(encoding="utf-8"))[1]
    files = ast.literal_eval((work / "lapse" / "COLLECT-00.toc").read_text(encoding="utf-8"))[0]
    unlisted = unlisted_packages({name.split(".")[0] for name, _, _ in modules}, notices_text())
    if unlisted:
        sys.exit(f"packed but not in {NOTICES.name}: {', '.join(sorted(unlisted))}")
    strangers = from_elsewhere(files, (Path(sys.prefix), Path(sys.base_prefix), ROOT))
    if strangers:
        sys.exit("packed from outside the build environment:\n  " + "\n  ".join(strangers))
    gpl_only = gpl_only_qt(files)
    if gpl_only:
        sys.exit("Qt modules that are not under the LGPL:\n  " + "\n  ".join(gpl_only))
    return out / "Lapse"


def notices_text() -> str:
    return NOTICES.read_text(encoding="utf-8")


def add_ffmpeg(program: Path) -> None:
    """`ffmpeg/ffmpeg.exe`, its licence and the note on its source; the source archive in dist."""
    with zipfile.ZipFile(fetch(FFMPEG)) as archive:
        top = archive.namelist()[0].split("/")[0]
        exe = archive.read(f"{top}/bin/ffmpeg.exe")
        put(program / "ffmpeg" / "ffmpeg.exe", exe)
        for name in ("LICENSE", "README.txt"):
            put(program / "licenses" / "ffmpeg" / name, archive.read(f"{top}/{name}"))
    shown = run(program / "ffmpeg" / "ffmpeg.exe", "-hide_banner", "-version")
    encoders = run(program / "ffmpeg" / "ffmpeg.exe", "-hide_banner", "-encoders")
    if not shown.startswith(f"ffmpeg version {FFMPEG_VERSION} "):
        sys.exit(f"unexpected ffmpeg: {shown.splitlines()[0]}")
    for encoder in ENCODERS:
        if f" {encoder} " not in encoders:
            sys.exit(f"the bundled ffmpeg has no encoder {encoder}")

    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        for source in SOURCES:
            archive.write(fetch(source), source.path.name)
    name = f"Lapse-{__version__}-ffmpeg-source.zip"
    put(DIST / name, bundle.getvalue())
    note = SOURCE_NOTE.format(
        version=FFMPEG_VERSION,
        url=FFMPEG.url,
        sha256=FFMPEG.sha256,
        exe_sha256=hashlib.sha256(exe).hexdigest(),
        bundle=name,
        sources="\n".join(f"  {source.url}" for source in SOURCES),
        configuration=next(line for line in shown.splitlines() if line.startswith("config")),
    )
    put(program / "licenses" / "ffmpeg" / "SOURCE.txt", note.encode())


def add_licences(program: Path, inno: Path) -> None:
    """Every text of `required_texts` that ffmpeg and the packed web files do not bring."""
    licences = program / "licenses"
    for path in (ROOT / "LICENSE", NOTICES):
        put(program / path.name, path.read_bytes())
    for name in listed_packages(notices_text()):
        for file in metadata.distribution(name).files:
            inside = file.parts[1:]
            if file.parts[0].endswith(".dist-info") and LICENCE_FILE.search("/".join(inside)):
                if inside[0] == "licenses":
                    inside = inside[1:]
                target = licences / "python-packages" / name / Path(*inside)
                put(target, file.locate().read_bytes())
    put(licences / "Python" / "LICENSE.txt", Path(sys.base_prefix, "LICENSE.txt").read_bytes())
    for file in metadata.distribution("pyinstaller").files:
        if file.name == "COPYING.txt":
            put(licences / "PyInstaller" / file.name, file.locate().read_bytes())
    put(licences / "InnoSetup" / "license.txt", (inno / "license.txt").read_bytes())
    for path in (HERE / "licenses").iterdir():
        put(licences / "Qt" / path.name, path.read_bytes())
    qt = f"PySide6 {metadata.version('PySide6')}"
    if not (licences / "Qt" / "Qt-third-party.txt").read_text("utf-8").startswith(f"{qt}\n"):
        sys.exit(f"Qt-third-party.txt is not for {qt}: run tools/installer/qt_notices.py")


def unpack_inno() -> Path:
    folder = WORK / "innosetup"
    with zipfile.ZipFile(fetch(INNO_SETUP)) as package:
        for name in package.namelist():
            if name.startswith("tools/") or name == "license.txt":
                put(folder / name, package.read(name))
    return folder


def run(program: Path, *args: str | Path, outputs: tuple[Path, ...] = ()) -> str:
    result = guard.run([program, *args], outputs=outputs, cwd=WORK)
    text = result.stdout.decode("utf-8", "replace")
    if result.returncode != 0:
        errors = result.stderr.decode("utf-8", "replace")
        sys.exit(f"{program.name} failed ({result.returncode}):\n{text[-3000:]}\n{errors[-3000:]}")
    return text


def compile_setup(program: Path, inno: Path) -> Path:
    texts = {
        code: json.loads((ROOT / "lapse" / "lang" / f"{code}.json").read_text(encoding="utf-8"))
        for code in ("en", "zh")
    }
    run(
        inno / "tools" / "ISCC.exe",
        "/Q",
        f"/DVersion={__version__}",
        f"/DSource={program}",
        f"/DIcon={ROOT / 'lapse' / 'lapse.ico'}",
        f"/DUninstallEn={texts['en']['installer.uninstall']}",
        f"/DUninstallZh={texts['zh']['installer.uninstall']}",
        f"/O{DIST}",
        HERE / "lapse.iss",
        outputs=(DIST,),
    )
    return DIST / f"Lapse-{__version__}-setup.exe"


def main(tag: str = f"v{__version__}") -> int:
    if tag != f"v{__version__}":
        sys.exit(f"the tag is {tag}, but lapse/__init__.py says {__version__}")
    started = time.monotonic()
    guard.init([ROOT / "lapse"])  # the sources that go in are read, never written
    for folder in (WORK, DIST):
        guard.make_dir(folder, parents=True, exist_ok=True)

    program = pack()
    inno = unpack_inno()
    add_ffmpeg(program)
    add_licences(program, inno)
    missing = missing_texts(program, notices_text())
    if missing:
        sys.exit("licence texts missing in the program folder:\n  " + "\n  ".join(missing))
    if not (program / "Lapse.exe").is_file():
        sys.exit("Lapse.exe is missing")
    if run(program / "lapse-cli.exe", "--version").strip() != f"lapse {__version__}":
        sys.exit("lapse-cli.exe does not run")
    setup = compile_setup(program, inno)

    sizes = [(path.stat().st_size, path) for path in program.rglob("*") if path.is_file()]
    print(f"\n{setup}\n  installer  {setup.stat().st_size / 1e6:7.1f} MB")
    print(f"  installed  {sum(size for size, _ in sizes) / 1e6:7.1f} MB in {len(sizes)} files")
    for size, path in sorted(sizes, reverse=True)[:8]:
        print(f"             {size / 1e6:7.1f} MB  {path.relative_to(program).as_posix()}")
    print(f"  built in   {(time.monotonic() - started) / 60:7.1f} min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
