from pathlib import Path

import pytest

from tapiceria.core.config import load_config
from tapiceria.ui.backup_view import fmt_size


def ini(tmp_path, text):
    p = tmp_path / "app.ini"
    p.write_text(text, encoding="utf-8")
    return p


def test_configuracion_completa_y_contrasena_con_porcentaje(tmp_path):
    cfg = load_config(ini(tmp_path, "[database]\nhost=10.0.0.5\nport=3307\nname=erp\nuser=u\n"
                                    f"password=abc%def%1\n[backup]\nfolder={tmp_path / 'copias'}\nkeep=7\n"
                                    "auto_hours=12\nbin_dir=C:\\MariaDB\\bin\n"))
    assert (cfg.db.host, cfg.db.port, cfg.db.name, cfg.db.password) == ("10.0.0.5", 3307, "erp", "abc%def%1")
    assert (cfg.backup_keep, cfg.backup_auto_hours) == (7, 12)
    assert cfg.backup_folder == tmp_path / "copias" and cfg.backup_bin_dir == Path("C:\\MariaDB\\bin")


def test_valores_por_defecto_y_limites(tmp_path):
    cfg = load_config(ini(tmp_path, "[database]\npassword=x\n[backup]\nkeep=0\nauto_hours=-5\n"))
    assert cfg.backup_keep == 1 and cfg.backup_auto_hours == 0 and cfg.backup_bin_dir is None
    cfg = load_config(ini(tmp_path, "[database]\npassword=x\n"))
    assert cfg.backup_auto_hours == 24 and cfg.backup_keep == 14


def test_sin_fichero_mensaje_claro(tmp_path):
    with pytest.raises(FileNotFoundError, match="app.example.ini"):
        load_config(tmp_path / "no_existe.ini")


@pytest.mark.parametrize("n,txt", [(0, "0 B"), (900, "900 B"), (2048, "2,0 KB"),
                                    (5 * 1024 ** 2, "5,0 MB"), (3 * 1024 ** 3, "3,0 GB")])
def test_tamano_legible(n, txt):
    assert fmt_size(n) == txt


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252"])
def test_lee_app_ini_en_utf8_con_bom_o_ansi(tmp_path, encoding):
    """El instalador (NSIS) escribe en ANSI y el Bloc de notas puede añadir BOM."""
    p = tmp_path / "app.ini"
    p.write_bytes("[database]\nhost=srv\nuser=u\npassword=contraseña_ñ€1\n".encode(encoding))
    assert load_config(p).db.password == "contraseña_ñ€1" and load_config(p).db.host == "srv"
