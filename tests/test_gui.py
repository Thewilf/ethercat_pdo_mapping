"""Smoke test of both Tk front-ends (needs a display, e.g. xvfb-run)."""
import json
import os

import pytest

from conftest import SERVO

tk = pytest.importorskip("tkinter")
pytestmark = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="no X display (use xvfb-run)")


@pytest.fixture(autouse=True)
def no_dialogs(monkeypatch):
    from tkinter import messagebox
    for name in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(messagebox, name, lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)


def test_mapper_gui(tmp_path):
    from ecat_tools.gui_mapper import PDOMapperApp
    app = PDOMapperApp()
    try:
        app.esi_path.set(SERVO)
        app._load_esi()
        app.update()
        assert app._proj_fields["name"].get() == "Servo_Drive_2_axis_CoE"
        assert set(app.rx_vars) == {"0x1600", "0x1610"}
        app.rx_vars["0x1600"][2].set(False)          # drop Target velocity
        app._generate()
        rx = app._json_data["PDOMap"][0]["RxPDO"]
        assert [e["name"] for e in rx[0]["entries"]] == ["Controlword", "Target position", "Modes of operation", ""]
        app.rx_vars["0x1610"][0].set(False)          # partial selection of a fixed PDO
        app._json_data = None
        app._generate()
        assert app._json_data is None
    finally:
        app.destroy()


def test_codegen_gui(tmp_path):
    from ecat_tools.esi import DEFAULT_PROJECT, DEFAULT_SLAVE, build_json, parse_esi, select_all
    from ecat_tools.gui_codegen import App
    esi = parse_esi(SERVO)
    j = build_json(dict(DEFAULT_PROJECT, name="servo"), DEFAULT_SLAVE, esi, select_all(esi))
    path = tmp_path / "servo.json"
    path.write_text(json.dumps(j))
    app = App()
    try:
        app._json_path.set(str(path))
        app._load_json()
        app._out_path.set(str(tmp_path))
        app._preview()
        assert "servo_pdo.c" in app._files
        app._generate()
        assert (tmp_path / "servo" / "CMakeLists.txt").is_file()
        overview = app._ov_text.get("1.0", "end")
        assert "Limit_switch_2" in overview and "padding" in overview
    finally:
        app.destroy()
