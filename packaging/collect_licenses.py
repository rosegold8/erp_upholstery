"""Reúne los textos de licencia de las dependencias de ejecución y genera un resumen.

    python packaging/collect_licenses.py <carpeta_destino>     copia licencias + THIRD_PARTY_NOTICES.txt
    python packaging/collect_licenses.py --markdown            imprime la tabla en Markdown
"""
from __future__ import annotations

import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

FONTS = Path(__file__).resolve().parents[1] / "src" / "tapiceria" / "reports" / "fonts"
RUNTIME_ROOTS = ["PySide6-Essentials", "PyMySQL", "argon2-cffi", "cryptography", "reportlab", "openpyxl"]


def runtime_distributions() -> dict[str, metadata.Distribution]:
    """Cierre transitivo de las dependencias de ejecución (ignora extras y otras plataformas)."""
    found: dict[str, metadata.Distribution] = {}
    todo = [canonicalize_name(n) for n in RUNTIME_ROOTS]
    while todo:
        name = todo.pop()
        if name in found:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        found[name] = dist
        for raw in dist.requires or []:
            req = Requirement(raw)
            if req.marker and not req.marker.evaluate({"extra": ""}):
                continue
            todo.append(canonicalize_name(req.name))
    return found


def license_of(dist: metadata.Distribution) -> str:
    md = dist.metadata
    expr = md.get("License-Expression")
    if expr:
        return expr
    lic = (md.get("License") or "").strip()
    if lic and len(lic) < 60 and "\n" not in lic:
        return lic
    classes = [c.split("::")[-1].strip() for c in md.get_all("Classifier") or []
               if c.startswith("License ::") and "OSI Approved" not in c.split("::")[-1]]
    if classes:
        return ", ".join(classes)
    return lic.splitlines()[0] if lic else "(ver paquete)"


def license_files(dist: metadata.Distribution) -> list[Path]:
    out = []
    for f in dist.files or []:
        n = f.name.upper()
        if re.match(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", n) and "dist-info" in str(f).lower():
            out.append(Path(dist.locate_file(f)))
    return out


def rows() -> list[tuple[str, str, str]]:
    return sorted(((d.metadata["Name"], d.version, license_of(d))
                   for d in runtime_distributions().values()), key=lambda r: r[0].lower())


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--markdown":
        print("| Paquete | Versión | Licencia |\n|---|---|---|")
        for n, v, l in rows():
            print(f"| {n} | {v} | {l} |")
        return 0
    if not argv:
        print(__doc__)
        return 1
    dest = Path(argv[0])
    dest.mkdir(parents=True, exist_ok=True)
    lines = ["Componentes de terceros incluidos en Tapicerías Perales", "=" * 52, ""]
    for dist in runtime_distributions().values():
        name = dist.metadata["Name"]
        lines.append(f"{name} {dist.version} — {license_of(dist)}")
        for i, f in enumerate(license_files(dist)):
            if f.is_file():
                shutil.copyfile(f, dest / f"{canonicalize_name(name)}_{i}_{f.name}")
    for f in sorted(FONTS.glob("*-OFL.txt")):
        lines.append(f"Fuente {f.name.removesuffix('-OFL.txt')} — OFL-1.1")
        shutil.copyfile(f, dest / f.name)
    lines += ["", "Qt/PySide6 se distribuye bajo LGPL-3.0: las bibliotecas Qt se incluyen como ficheros",
              "independientes en la carpeta de la aplicación y pueden sustituirse por otra versión.",
              "Código fuente de PySide6: https://code.qt.io/cgit/pyside/pyside-setup.git/", ""]
    (dest / "THIRD_PARTY_NOTICES.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"Licencias recogidas en {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
