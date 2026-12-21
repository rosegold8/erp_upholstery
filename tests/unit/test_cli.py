import pytest

from tapiceria import __version__, cli
from tapiceria.core.config import AppConfig, DbConfig


def test_version(capsys):
    assert cli.main(["version"]) == 0
    assert __version__ in capsys.readouterr().out


def test_comando_obligatorio():
    with pytest.raises(SystemExit):
        cli.main([])


def test_check_sin_base_de_datos_devuelve_error_sin_excepcion(tmp_path):
    cfg = AppConfig(db=DbConfig(host="127.0.0.1", port=1), backup_folder=tmp_path / "bk")
    lines = []
    assert cli.cmd_check(cfg, out=lines.append) == 1
    assert any("[FALLO]" in ln and "base de datos" in ln for ln in lines)


def test_falta_fichero_de_configuracion(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TAPICERIA_CONFIG", str(tmp_path / "no_existe.ini"))
    assert cli.main(["check"]) == 1
    assert "app.example.ini" in capsys.readouterr().err


def test_version_del_paquete_con_formato_semver():
    assert len(__version__.split(".")) == 3 and all(p.isdigit() for p in __version__.split("."))
