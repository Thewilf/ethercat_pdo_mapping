import json
import re

import pytest

from conftest import GATEWAY, SERVO
from ecat_tools.codegen import CodegenError, build_model, c_ident, entry_kind, generate_all, normalize_cfg
from ecat_tools.esi import DEFAULT_PROJECT, DEFAULT_SLAVE, build_json, parse_esi, select_all


def mapping(path, **slave):
    esi = parse_esi(path)
    return build_json(dict(DEFAULT_PROJECT, name=esi["device_name"]), dict(DEFAULT_SLAVE, **slave), esi, select_all(esi))


@pytest.mark.parametrize("name, ident", [
    ("Target position", "Target_position"),
    ("Servo Drive 2-axis (CoE)", "Servo_Drive_2_axis_CoE"),
    ("1st value", "_1st_value"),
    ("int", "int_"),
    ("Đầu vào số 1", "Dau_vao_so_1"),
    ("", "x"),
])
def test_c_ident(name, ident):
    assert c_ident(name) == ident


def test_entry_kinds():
    assert entry_kind("BOOL", 1) == "BIT"
    assert entry_kind("REAL", 32) == "REAL"
    assert entry_kind("WORD", 16) == "U16"
    assert entry_kind("STRANGE", 16) == "U16"          # unknown name, known width
    with pytest.raises(CodegenError):
        entry_kind("BIT2", 2)
    with pytest.raises(CodegenError):
        entry_kind("UDINT", 16)                       # type and length disagree


def test_servo_model():
    m = build_model(mapping(SERVO), {})
    assert m["prj"] == "Servo_Drive_2_axis_CoE"
    p = m["tx"][1]
    idents = [e["ident"] for e in p["data"]]
    assert idents == ["Statusword", "Position_actual_value", "Digital_inputs", "Limit_switch",
                      "Limit_switch_2", "DC_bus_voltage"]
    assert len(p["entries"]) == 7                     # padding kept in the PDO table


def test_sync_managers_grouped():
    files = generate_all({}, mapping(SERVO))
    pdo_c = files["Servo_Drive_2_axis_CoE_pdo.c"]
    assert "{2, EC_DIR_OUTPUT, 2, slave_0_pdos + 0, EC_WD_ENABLE}" in pdo_c
    assert "{3, EC_DIR_INPUT , 2, slave_0_pdos + 2, EC_WD_DISABLE}" in pdo_c
    assert pdo_c.count("{0x0000, 0x00,") == 4         # padding entries
    ecat_c = files["Servo_Drive_2_axis_CoE.c"]
    assert "EC_READ_BIT(pd + off_1a10_byte[i].Limit_switch, off_1a10_bit[i].Limit_switch)" in ecat_c
    assert "EC_WRITE_BIT(pd + off_1610_byte[i].Brake_release, off_1610_bit[i].Brake_release," in ecat_c
    assert "EC_READ_REAL" in ecat_c
    assert "0x0000" not in ecat_c.split("domain_regs[]")[1].split("};")[0]


def test_sm_sorting():
    j = mapping(SERVO)
    j["PDOMap"][0]["TxPDO"][0]["sm"] = 4            # 0x1A00 on SM4, 0x1A10 on SM3
    pdo_c = generate_all({}, j)["Servo_Drive_2_axis_CoE_pdo.c"]
    assert pdo_c.index("{0x1A10, 7") < pdo_c.index("{0x1A00, 7")
    assert "{3, EC_DIR_INPUT , 1, slave_0_pdos + 2, EC_WD_DISABLE}" in pdo_c
    assert "{4, EC_DIR_INPUT , 1, slave_0_pdos + 3, EC_WD_DISABLE}" in pdo_c


def test_copies_and_dc():
    j = mapping(GATEWAY, copies=3, pos=2, dc=True, dc_ref_clock=1)
    files = generate_all({}, j)
    c = files["CanGateway.c"]
    assert "SLAVE_POS + 2, SLAVE_ID, 0x6000, 0x05" in c
    assert "ecrt_master_select_reference_clock(master, sc[1])" in c
    assert "ecrt_master_sync_slave_clocks(master);" in c
    assert "#define NUM_OF_F0_SLAVES  (3)" in files["main.h"]
    j["ProjectInfo"][2]["DCRefClock"] = 3
    with pytest.raises(CodegenError):
        generate_all({}, j)


def test_no_dc_code_without_dc():
    c = generate_all({}, mapping(GATEWAY))["CanGateway.c"]
    assert "application_time" not in c and "ecrt_slave_config_dc" not in c


def test_original_json_format_still_accepted():
    """JSON written by the first version of the mapper (decimal sub-index strings, 0x ids)."""
    j = json.loads(json.dumps(mapping(GATEWAY)))
    j["ProjectInfo"][0]["Language"] = "c++"
    for p in j["PDOMap"][0]["TxPDO"]:
        for e in p["entries"]:
            e["subIndex"] = str(int(e["subIndex"]))
    files = generate_all({"ecat_inc": "/usr/local/include", "ecat_lib": "/usr/local/lib"}, j)
    assert 'set(ETHERLAB_DIR "/usr/local"' in files["CMakeLists.txt"]


@pytest.mark.parametrize("cfg", [{"cycle_ns": 1000}, {"rt_prio": 0}, {"print_interval_ms": 1}, {"cycle_ns": "abc"}])
def test_bad_settings(cfg):
    with pytest.raises(CodegenError):
        normalize_cfg(cfg)


def test_settings_reach_code():
    files = generate_all({"cycle_ns": 250000, "rt_prio": 90, "cpu_affinity": 2, "max_reconnect": 500},
                         mapping(GATEWAY))
    assert "#define CYCLE_NS       250000u" in files["main.h"]
    assert "#define MAX_RECONNECT  500u" in files["main.h"]
    assert "#define RT_PRIORITY        90" in files["main.c"]
    assert "#define CPU_AFFINITY       2" in files["main.c"]


def test_identifiers_are_valid_c():
    files = generate_all({}, mapping(SERVO))
    for name in files:
        assert re.fullmatch(r"[A-Za-z0-9_.]+", name), name
