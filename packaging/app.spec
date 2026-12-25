# PyInstaller recipe. Run from the repository root: pyinstaller packaging/app.spec
# One folder, not one file: a one-file build unpacks itself at every start, which is slower and
# looks more suspicious to antivirus programs.
import sys
from importlib import metadata
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from app.config import APP_NAME, VERSION  # noqa: E402

NAME = "HaberOzetleyici"
ICON = str(ROOT / "packaging" / "icon.png")


def licenses():
    """The license texts of the installed packages, which have to travel with the app."""
    for package in metadata.distributions():
        for file in package.files or []:
            if file.name.lower().startswith(("licen", "copying", "notice")):
                yield str(file.locate()), f"licenses/{package.metadata['Name']}"


analysis = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "locales"), "locales"),
        (str(ROOT / "prompts"), "prompts"),
        (str(ROOT / "app" / "web"), "app/web"),
        (str(ROOT / "LICENSE"), "."),
        (str(ROOT / "CHANGELOG.md"), "."),
        *licenses(),
        *collect_data_files("trafilatura"),
    ],
    excludes=["tkinter", "PIL", "numpy", "matplotlib", "IPython", "pytest", "PyQt5", "PyQt6"],
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    exclude_binaries=True,
    name=NAME,
    icon=ICON,
    console=False,
    upx=False,
)
folder = COLLECT(exe, analysis.binaries, analysis.datas, name=NAME, upx=False)

if sys.platform == "darwin":
    BUNDLE(
        folder,
        name=f"{APP_NAME}.app",
        icon=ICON,
        bundle_identifier="io.github.h-ibo.haber-ozetleyici",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": APP_NAME,
            "CFBundleLocalizations": ["en"],
            "NSHighResolutionCapable": True,
            # The window shows the app's own server on 127.0.0.1.
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        },
    )
