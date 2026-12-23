# Third-party notices

Lapse itself is under the MIT licence (`LICENSE`). This file lists the third-party software and
fonts Lapse uses, and what a binary distribution (the Windows installer) has to ship with them.

Two things are different today and in an installer:

- **The source repository** contains only the files in section 2 (front-end libraries and fonts).
  The Python packages in section 1 are downloaded by `uv sync`; ffmpeg and LightCraft are programs
  the user installs.
- **The Windows installer** contains everything in sections 1 to 3 in binary form except LightCraft,
  so the obligations in section 4 apply to it. In the installed folder the licence texts are in
  `licenses`.

Versions are the ones pinned in `uv.lock` and in the two `VERSIONS.md` files. A test
(`tests/test_third_party_notices.py`) fails when a runtime package in `uv.lock`, its version, or a
third-party file under `lapse/web/` is missing here.

## 1. Python packages (runtime dependencies in `uv.lock`)

Licences are the packages' own declarations (their `License-Expression` or licence file), read
from the installed packages on 2026-12-23.

| Package | Version | Licence | Source |
| --- | --- | --- | --- |
| annotated-types | 0.8.0 | MIT | https://github.com/annotated-types/annotated-types |
| anyio | 4.16.0 | MIT | https://github.com/agronholm/anyio |
| attrs | 26.1.0 | MIT | https://github.com/python-attrs/attrs |
| cffi | 2.1.1 | MIT-0 | https://github.com/python-cffi/cffi |
| click | 8.5.1 | BSD-3-Clause | https://github.com/pallets/click |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | https://github.com/pyca/cryptography |
| exifread | 3.5.1 | BSD-3-Clause | https://github.com/ianare/exif-py |
| h11 | 0.16.0 | MIT | https://github.com/python-hyper/h11 |
| httpcore2 | 2.16.2 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| httpx2 | 2.16.2 | BSD-3-Clause | https://github.com/pydantic/httpx2 |
| httpx2-jsfetch | 1.0 | not checked (see note) | https://pypi.org/project/httpx2-jsfetch/ |
| idna | 3.20 | BSD-3-Clause | https://github.com/kjd/idna |
| jsonschema | 4.26.0 | MIT | https://github.com/python-jsonschema/jsonschema |
| jsonschema-specifications | 2025.9.1 | MIT | https://github.com/python-jsonschema/jsonschema-specifications |
| mcp | 2.3.0 | MIT | https://modelcontextprotocol.io |
| mcp-types | 2.3.0 | MIT | https://modelcontextprotocol.io |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://numpy.org |
| opentelemetry-api | 1.45.2 | Apache-2.0 | https://github.com/open-telemetry/opentelemetry-python |
| pillow | 13.0.0 | MIT-CMU | https://github.com/python-pillow/Pillow |
| pycparser | 3.12 | BSD-3-Clause | https://github.com/eliben/pycparser |
| pydantic | 2.14.4 | MIT | https://github.com/pydantic/pydantic |
| pydantic-core | 2.50.5 | MIT | https://github.com/pydantic/pydantic |
| pyjwt | 2.15.1 | MIT | https://github.com/jpadilla/pyjwt |
| pyside6 | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | https://pyside.org |
| pyside6-addons | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | https://pyside.org |
| pyside6-essentials | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | https://pyside.org |
| pyside6-pdf | 6.12.0.140 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | https://pyside.org |
| pyside6-webengine | 6.12.0.140 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | https://pyside.org |
| python-multipart | 0.0.34 | Apache-2.0 | https://github.com/Kludex/python-multipart |
| pywin32 | 312 | PSF, with bundled parts under their own licences (see note) | https://github.com/mhammond/pywin32 |
| rawpy | 0.28.0 | MIT; bundles LibRaw (LGPL-2.1 OR CDDL-1.0) | https://github.com/letmaik/rawpy |
| referencing | 0.37.0 | MIT | https://github.com/python-jsonschema/referencing |
| rpds-py | 2026.9.1 | MIT | https://github.com/crate-py/rpds |
| scipy | 1.18.1 | BSD-3-Clause, with bundled parts under their own permissive licences | https://scipy.org |
| shiboken6 | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | https://pyside.org |
| sse-starlette | 3.7.1 | BSD-3-Clause | https://github.com/sysid/sse-starlette |
| starlette | 1.10.0 | BSD-3-Clause | https://github.com/Kludex/starlette |
| truststore | 0.10.5 | MIT | https://github.com/sethmlarson/truststore |
| typing-extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| typing-inspection | 0.4.5 | MIT | https://github.com/pydantic/typing-inspection |
| uvicorn | 0.54.0 | BSD-3-Clause | https://github.com/Kludex/uvicorn |

Notes:

- **httpx2-jsfetch** is installed only when `sys_platform == 'emscripten'` (a browser build of
  Python). It is never installed on Windows and does not go into the installer; its licence was
  not checked.
- **pywin32** is installed only on Windows. Its metadata says `License: PSF`. The Windows wheel
  (checked on 2026-12-23) also carries separate licence files for the parts it bundles, in
  `dist-info/licenses`: adodbapi, com, isapi, pythonwin (which includes Scintilla and IDLE code)
  and win32. They go into the installer with the package.
- **PySide6 / Qt** (`pyside6*`, `shiboken6`): Lapse uses them under LGPL-3.0. The wheels contain
  the Qt libraries, and Qt WebEngine contains Chromium and its own long list of third-party code.
- **rawpy** wheels contain LibRaw. The Windows wheel of 0.28.0 (checked on 2026-12-23) holds two
  DLLs: `raw_r.dll` (LibRaw) and `vcomp140.dll` (the Microsoft Visual C++ OpenMP runtime, see
  section 3), and its `dist-info/licenses` holds `LICENSE` and `LICENSE.LibRaw`. The Linux wheel
  bundles a different set (LibRaw, libjpeg, Little CMS 2, JasPer, libgomp); only the Windows
  wheel matters for the installer. Lapse uses LibRaw under LGPL-2.1.
- **numpy, scipy, pillow** wheels bundle further libraries (for example OpenBLAS, libjpeg, zlib,
  libpng, FreeType); their licence texts are inside each wheel's `*.dist-info/licenses` folder.

## 2. Files in this repository (`lapse/web/`)

| File | What | Version | Licence | Licence text | Source |
| --- | --- | --- | --- | --- | --- |
| `lapse/web/vendor/react.production.min.js` | React | 18.3.1 | MIT | `lapse/web/vendor/LICENSE-react.txt` | https://unpkg.com/react@18.3.1/ |
| `lapse/web/vendor/react-dom.production.min.js` | ReactDOM | 18.3.1 | MIT | `lapse/web/vendor/LICENSE-react-dom.txt` | https://unpkg.com/react-dom@18.3.1/ |
| `lapse/web/vendor/htm.umd.js` | htm | 3.1.1 | Apache-2.0 | `lapse/web/vendor/LICENSE-htm.txt` | https://unpkg.com/htm@3.1.1/ |
| `lapse/web/design-system/fonts/Doto-Black.woff2` | Doto (font) | @fontsource/doto 5.3.0 | OFL-1.1 | `lapse/web/design-system/fonts/LICENSE-Doto.txt` | https://unpkg.com/@fontsource/doto@5.3.0/ |
| `lapse/web/design-system/fonts/IBMPlexMono-Regular.woff2` | IBM Plex Mono (font) | @ibm/plex-mono 1.1.0 | OFL-1.1 | `lapse/web/design-system/fonts/LICENSE-IBMPlexMono.txt` | https://unpkg.com/@ibm/plex-mono@1.1.0/ |
| `lapse/web/design-system/fonts/IBMPlexMono-Medium.woff2` | IBM Plex Mono (font) | @ibm/plex-mono 1.1.0 | OFL-1.1 | `lapse/web/design-system/fonts/LICENSE-IBMPlexMono.txt` | https://unpkg.com/@ibm/plex-mono@1.1.0/ |
| `lapse/web/design-system/fonts/IBMPlexMono-SemiBold.woff2` | IBM Plex Mono (font) | @ibm/plex-mono 1.1.0 | OFL-1.1 | `lapse/web/design-system/fonts/LICENSE-IBMPlexMono.txt` | https://unpkg.com/@ibm/plex-mono@1.1.0/ |

Exact source URLs and SHA-256 sums are in `lapse/web/vendor/VERSIONS.md` and
`lapse/web/design-system/fonts/VERSIONS.md`. The licence texts already sit next to the files, so
the repository and anything that copies `lapse/web/` whole meets these licences.

## 3. Programs Lapse runs but does not contain

| Program | Used for | Licence | In the repository | In an installer |
| --- | --- | --- | --- | --- |
| ffmpeg | Encoding the video | LGPL-2.1-or-later; a build with libx264 or libx265 is GPL-2.0-or-later as a whole | no, found through `LAPSE_FFMPEG` or `PATH` | yes, as the separate program `ffmpeg/ffmpeg.exe`: the unchanged gyan.dev 9.1 essentials build, GPL-3.0-or-later; origin, hashes and source in `licenses/ffmpeg/SOURCE.txt` |
| LightCraft | Developing and rendering every frame | MIT OR Apache-2.0 (the 0.23.0 release ships `LICENSE-MIT` and `LICENSE-APACHE`) | no, the user installs it | not included |
| Microsoft Visual C++ OpenMP runtime (`vcomp140.dll`) | Used by LibRaw inside the rawpy Windows wheel | Microsoft Visual C++ Redistributable terms (proprietary, redistribution allowed under those terms) | no | yes, as part of the rawpy wheel |
| Python | Running Lapse | PSF-2.0 | no | yes |
| PyInstaller | The start-up code in `Lapse.exe` and `lapse-cli.exe` | GPL-2.0-or-later with an exception that allows any licence for the programs it makes | no | yes, its start-up code |
| Inno Setup | The setup and uninstall programs | Inno Setup License | no | yes, its setup and uninstall code |

## 4. What the Windows installer has to do

`tools/build_installer.py` puts all of this in place and stops when a text is missing. The list
states the licences' conditions as the project understands them; it is not legal advice.

1. **Lapse**: include `LICENSE`.
2. **Every Python package in section 1 that is installed on Windows**: include its licence files.
   They are in each package's `*.dist-info/licenses` folder (older packages: `*.dist-info`), so
   the simplest way is to keep the `*.dist-info` folders in the installed tree and not strip
   them. For Apache-2.0 packages also keep any `NOTICE` file.
3. **Qt / PySide6 (LGPL-3.0)**:
   - ship the LGPL-3.0 and GPL-3.0 licence texts and say in the installed notices that Lapse uses
     Qt and PySide6 under LGPL-3.0;
   - leave out the Qt modules that are offered only under the GPL or a commercial licence, such as
     Qt Virtual Keyboard, which PySide6 brings along; the build stops when one is packed;
   - keep Qt and PySide6 as separate, replaceable files (the DLLs and `.pyd` files as they come
     in the wheels, not merged into one executable), so a user can swap in their own build;
   - say where the source is: the Qt and PySide6 source for the exact version, at
     https://download.qt.io/official_releases/QtForPython/ and https://code.qt.io;
   - do not add licence terms that forbid reverse engineering for debugging such replacements;
   - Qt WebEngine: ship its third-party notices (Chromium and others). Qt generates this list;
     take it from the Qt documentation for the exact version or from the wheel.
4. **LibRaw through rawpy (LGPL-2.1 OR CDDL-1.0, used under LGPL-2.1)**: ship the LGPL-2.1 text
   (`LICENSE.LibRaw` in rawpy's `dist-info`), keep the library as the separate file the wheel
   provides, and say where the source is (https://www.libraw.org and
   https://github.com/letmaik/rawpy, the versions the wheel was built from). Also ship the
   `vcomp140.dll` in the same wheel is a Microsoft Visual C++ Redistributable file: ship it
   unchanged, as the wheel provides it, under Microsoft's redistribution terms.
5. **ffmpeg**: choose one of two ways.
   - *Do not ship it.* The installer or first-run screen tells the user to install ffmpeg and
     where to point Lapse at it. No obligation for Lapse.
   - *Ship `ffmpeg.exe` next to Lapse.* Lapse runs it as a separate program, so Lapse's own
     licence stays MIT. For ffmpeg itself: a build with libx264 or libx265 is under GPL
     (GPL-2.0-or-later; GPL-3.0-or-later if it was built with `--enable-version3`). Ship the GPL
     text, state the exact build (version and configure line, printed by `ffmpeg -version`) and
     where it came from, and provide the corresponding source of ffmpeg, x264 and x265 for that
     exact build: either host the source archives with the release, or include a written offer
     valid for three years. A link to someone else's download page alone is not enough under
     GPL-2.0. H.264 and H.265 are also covered by patents; that is separate from copyright and
     is the owner's decision.
6. **Python**, if the installer carries it: include Python's `LICENSE.txt`.
7. **Front-end files and fonts** (section 2): copy `lapse/web/` whole, with the `LICENSE-*.txt`
   files. The OFL-1.1 fonts may be bundled with software; they may not be sold on their own, and
   a modified font may not keep the reserved font name.
8. Put this file and the collected licence texts where the user can find them (an
   "Open-source licences" entry or a `licenses` folder in the install directory).

## 5. The `reference/` folder

`reference/` holds the prototype code copied from the owner's earlier repository and a copy of
the old design system. Nothing in it is imported or shipped. Findings, for the owner to decide
(this file changes nothing in `reference/`):

- **Code** (`reference/*.py`): written for the earlier private project. It can stay public under
  this repository's MIT licence only if the owner holds all the rights to it. It contains no
  third-party code that was found in this review, but the review looked at file headers and
  imports, not at every line.
- **Fonts** (`reference/design-system/fonts/`): IBM Plex Sans and IBM Plex Mono `.woff2` files
  under OFL-1.1, with no licence text next to them. OFL-1.1 requires the copyright notice and
  the licence to go with every copy, so as published today this folder does not meet the font
  licence.
- **Conclusion**: the simplest fix is to delete `reference/`, which `spec/00-overview.md` §5
  already plans once porting is done; it stays in the git history either way. The alternative is
  to add the OFL-1.1 text for IBM Plex next to those fonts.
