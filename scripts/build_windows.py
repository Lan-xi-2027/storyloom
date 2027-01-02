"""Build a portable Windows desktop application with PyInstaller.

Run from the repository: python scripts/build_windows.py
Optional dependencies: python -m pip install -e '.[windows-build]'
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from storyloom import __version__

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
BUILD = ROOT / "build" / "windows"
DIST = ROOT / "dist" / "desktop"
APP_NAME = "StoryLoom"


def make_icon() -> Path:
    """Rasterize the project's original SVG design without external assets."""
    try:
        import cairosvg
    except ImportError:
        # Pillow fallback uses the same geometry and palette; no network is needed.
        image = Image.new("RGBA", (512, 512), "#1c2e25")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((8, 8, 504, 504), radius=116, fill="#1c2e25")
        draw.polygon([(130, 98), (286, 98), (382, 194), (382, 414), (130, 414)], fill="#f2eee2")
        draw.polygon([(286, 98), (286, 194), (382, 194)], fill="#c9d8c9")
        outline = [(130, 98), (286, 98), (382, 194), (382, 414), (130, 414), (130, 98)]
        draw.line(outline, fill="#0e1915", width=14)
        for y, width in ((252, 132), (300, 102), (348, 78)):
            draw.line((182, y, 182 + width, y), fill="#829585", width=16)
        thread = [(106, 372), (170, 326), (234, 342), (288, 362), (338, 350), (404, 300)]
        draw.line(thread, fill="#e4a578", width=24, joint="curve")
    else:
        png = cairosvg.svg2png(url=str(ASSETS / "icon.svg"), output_width=512, output_height=512)
        from io import BytesIO

        image = Image.open(BytesIO(png)).convert("RGBA")
    target = ASSETS / "storyloom.ico"
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    image.save(target, sizes=sizes)
    return target


def version_file() -> Path:
    numbers = [int(part) for part in __version__.split(".")]
    parts = [*numbers, 0, 0, 0][:4]
    values = ", ".join(str(int(part)) for part in parts)
    target = BUILD / "version_info.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({values}), prodvers=({values}), mask=0x3f,
    flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Lan-xi-2027'),
      StringStruct('FileDescription', 'StoryLoom local writing workbench'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'StoryLoom'),
      StringStruct('LegalCopyright', 'Copyright (c) 2026 Lan-xi-2027'),
      StringStruct('OriginalFilename', 'StoryLoom.exe'),
      StringStruct('ProductName', 'StoryLoom'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ])
""",
        encoding="utf-8",
    )
    return target


def build() -> Path:
    if sys.platform != "win32":
        raise SystemExit("The native Windows package must be built on Windows.")
    icon = make_icon()
    metadata = version_file()
    bundle = DIST / APP_NAME
    shutil.rmtree(bundle, ignore_errors=True)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--icon",
        str(icon),
        "--version-file",
        str(metadata),
        "--distpath",
        str(DIST),
        "--workpath",
        str(BUILD / "work"),
        "--specpath",
        str(BUILD),
        "--paths",
        str(ROOT / "src"),
        "--exclude-module",
        "webview",
        "--exclude-module",
        "pythonnet",
        "--exclude-module",
        "clr",
        # Mobile sync (optional LAN server) needs FastAPI/uvicorn at runtime.
        "--collect-all",
        "playwright",
        "--collect-all",
        "greenlet",
        "--collect-submodules",
        "uvicorn",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "qrcode.image.pil",
        "--hidden-import",
        "storyloom.mobile",
        "--hidden-import",
        "storyloom.mobile.app",
        "--hidden-import",
        "storyloom.mobile.routes",
        "--hidden-import",
        "storyloom.mobile.service",
        "--hidden-import",
        "storyloom.mobile.auth",
        "--hidden-import",
        "storyloom.mobile.constants",
        "--add-data",
        f"{ROOT / 'src' / 'storyloom' / 'mobile' / 'static'};storyloom/mobile/static",
        "--add-data",
        f"{ROOT / 'src' / 'storyloom' / 'migrations'};storyloom/migrations",
        "--add-data",
        f"{ROOT / 'src' / 'storyloom' / 'resources'};storyloom/resources",
        "--hidden-import",
        "storyloom.resources",
        str(ROOT / "src" / "storyloom" / "native" / "__main__.py"),
    ]
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    subprocess.run(command, cwd=ROOT, env=env, check=True)
    shutil.copy2(ROOT / "LICENSE", bundle / "LICENSE.txt")
    portable = ROOT / "docs" / "PORTABLE.txt"
    shutil.copy2(portable, bundle / "PORTABLE.txt")
    notices = bundle / "THIRD_PARTY_NOTICES"
    notices.mkdir(exist_ok=True)
    for directory in sorted((ROOT / ".venv" / "Lib" / "site-packages").glob("*.dist-info")):
        for license_file in sorted(directory.glob("LICENSE*")) + sorted(directory.glob("COPYING*")):
            if license_file.is_file():
                shutil.copy2(license_file, notices / f"{directory.name}-{license_file.name}")
    archive = DIST / f"StoryLoom-{__version__}-windows-x64-portable.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as output:
        for path in sorted(bundle.rglob("*")):
            if path.is_file():
                output.write(path, Path(APP_NAME) / path.relative_to(bundle))
    print(f"Portable application: {bundle / 'StoryLoom.exe'}")
    print(f"ZIP archive: {archive}")
    return bundle / "StoryLoom.exe"


if __name__ == "__main__":
    build()
