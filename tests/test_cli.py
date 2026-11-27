import json
import os

from conftest import SERVO
from ecat_tools.cli import codegen_main, mapper_main


def test_list(capsys):
    assert mapper_main([SERVO, "--list"]) == 0
    out = capsys.readouterr().out
    assert "RXPDO 0x1610 SM2 Outputs axis 2 fixed" in out
    assert "(padding)" in out


def test_mapper_then_codegen(tmp_path, capsys):
    j = tmp_path / "servo.json"
    assert mapper_main([SERVO, "-o", str(j), "--name", "axis", "--pdo", "0x1600", "--pdo", "0x1A00"]) == 0
    data = json.loads(j.read_text())
    assert data["ProjectInfo"][0]["Name"] == "axis"
    assert [p["index"] for p in data["PDOMap"][0]["RxPDO"]] == ["0x1600"]

    out = tmp_path / "out"
    assert codegen_main([str(j), "-o", str(out), "--cycle-us", "500"]) == 0
    assert (out / "axis" / "axis_pdo.c").is_file()
    assert "#define CYCLE_NS       500000u" in (out / "axis" / "main.h").read_text()
    # refuses to overwrite without --force
    assert codegen_main([str(j), "-o", str(out)]) == 1
    assert "--force" in capsys.readouterr().err
    assert codegen_main([str(j), "-o", str(out), "--force"]) == 0


def test_mapper_errors(tmp_path, capsys):
    assert mapper_main([str(tmp_path / "missing.xml")]) == 1
    assert mapper_main([SERVO, "--pdo", "0x9999"]) == 1
    assert "0x9999" in capsys.readouterr().err


def test_codegen_bad_json(tmp_path, capsys):
    f = tmp_path / "bad.json"
    f.write_text("{}")
    assert codegen_main([str(f), "-o", str(tmp_path)]) == 1
    assert os.listdir(tmp_path) == ["bad.json"]
    assert "error:" in capsys.readouterr().err
