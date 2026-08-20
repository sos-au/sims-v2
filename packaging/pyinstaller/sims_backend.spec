import os
from pathlib import Path

from PyInstaller.building.build_main import EXE, PYZ, Analysis
from PyInstaller.utils.hooks import collect_submodules

SPEC_DIR = Path(globals().get("SPECPATH", Path.cwd())).resolve()
ROOT = (
    SPEC_DIR.parents[1]
    if SPEC_DIR.name == "pyinstaller"
    else Path.cwd().resolve().parents[1]
)
BACKEND = ROOT / "apps" / "backend"


def data_files(directory: Path, destination: str) -> list[tuple[str, str]]:
    return [
        (str(path), str(Path(destination) / path.relative_to(directory).parent))
        for path in directory.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    ]


datas = data_files(BACKEND / "app" / "alembic", "app/alembic")
datas += data_files(BACKEND / "app" / "assets", "app/assets")
hiddenimports = collect_submodules("app.alembic.versions")
# Migrations call service helpers through imports that PyInstaller can miss when
# they are only reached during upgrade execution.
hiddenimports += collect_submodules("app.services")

a = Analysis(
    [str(BACKEND / "run_backend.py")],
    pathex=[str(BACKEND)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["app.tests"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="sims-backend",
    console=os.environ.get("SIMS_PYINSTALLER_CONSOLE") == "1",
)
