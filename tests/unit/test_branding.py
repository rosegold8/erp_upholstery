import re
from pathlib import Path

from tapiceria import cli
from tapiceria.core.branding import APP_NAME

INSTALLER = (Path(__file__).resolve().parents[2] / "packaging" / "installer.nsi").read_text(encoding="utf-8-sig")


def _define(name):
    return re.search(rf'^!define {name} "(.*?)"', INSTALLER, re.M).group(1)


def test_el_instalador_y_el_programa_usan_el_mismo_nombre(capsys):
    assert _define("APPNAME") == APP_NAME
    assert cli.main(["version"]) == 0 and APP_NAME in capsys.readouterr().out


def test_los_nombres_tecnicos_no_cambian():
    """De ellos depende que una actualización encuentre la instalación y la configuración anteriores."""
    assert (_define("APPDIR"), _define("EXE")) == ("Tapiceria ERP", "TapiceriaERP.exe")
    assert _define("UNINST_KEY").endswith("\\TapiceriaERP")
