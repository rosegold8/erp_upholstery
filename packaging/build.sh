#!/usr/bin/env bash
# Genera dist/TapiceriaERP/ en Linux o macOS (ejecutar desde la raíz del proyecto).
# Uso: ./packaging/build.sh [ruta/a/python]
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${1:-./.venv/bin/python}"
VERSION="$("$PY" -c "import sys; sys.path.insert(0,'src'); import tapiceria; print(tapiceria.__version__)")"
echo "== Tapicerías Perales $VERSION =="
"$PY" -m pip install --quiet -r requirements.txt
"$PY" -m PyInstaller packaging/tapiceria.spec --noconfirm --clean --distpath dist --workpath build
OUT="dist/TapiceriaERP"
mkdir -p "$OUT/db" "$OUT/config" "$OUT/docs"
cp db/schema.sql db/seed.sql db/setup_db.sql "$OUT/db/"
cp -r db/migrations "$OUT/db/"
cp config/app.example.ini "$OUT/config/"
cp docs/*.md "$OUT/docs/" 2>/dev/null || true
cp README.md "$OUT/"
"$PY" packaging/collect_licenses.py "$OUT/licenses"
"$OUT/TapiceriaERP-Admin" version
QT_QPA_PLATFORM=offscreen "$OUT/TapiceriaERP" --selftest
tar -C dist -czf "dist/TapiceriaERP-$VERSION-$(uname -s | tr A-Z a-z).tar.gz" TapiceriaERP
echo "Listo: dist/TapiceriaERP-$VERSION-*.tar.gz"
