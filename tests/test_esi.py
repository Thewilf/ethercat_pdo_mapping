import pytest

from conftest import GATEWAY, SERVO
from ecat_tools.esi import (DEFAULT_PROJECT, DEFAULT_SLAVE, EsiError, build_json, check_selection,
                            esi_int, list_devices, parse_esi, select_all, select_pdos)


def test_esi_int_formats():
    assert esi_int("#x1A00") == 0x1A00
    assert esi_int("0x10") == 16
    assert esi_int(" 402 ") == 402
    assert esi_int("", 7) == 7
    assert esi_int(None) == 0


def test_parse_servo():
    esi = parse_esi(SERVO)
    assert esi["device_name"] == "Servo Drive 2-axis (CoE)"
    assert esi["vendor_id"] == "0x00000ABC"
    assert esi["product_code"] == "0x00002002"
    assert esi["profile_no"] == 402
    assert esi["dc_assign_activate"] == "0x0300"
    assert [p["index"] for p in esi["rx_pdos"]] == ["0x1600", "0x1610"]
    assert [p["index"] for p in esi["tx_pdos"]] == ["0x1A00", "0x1A10"]
    rx2 = esi["rx_pdos"][1]
    assert rx2["fixed"] is True
    # '#x01' sub-index, 1-bit BOOL and padding entry
    assert rx2["entries"][2] == {"index": "0x70B0", "subIndex": "1", "name": "Brake release",
                                 "bitLen": 1, "dataType": "BOOL"}
    assert rx2["entries"][3]["index"] == "0x0000" and rx2["entries"][3]["bitLen"] == 15
    assert esi["rx_pdos"][0]["excludes"] == ["0x1601"]


def test_parse_gateway_without_profile():
    esi = parse_esi(GATEWAY)
    assert esi["profile_no"] == 0
    assert esi["dc_assign_activate"] is None
    assert len(esi["tx_pdos"][0]["entries"]) == 5


MULTI = """<?xml version="1.0"?>
<EtherCATInfo xmlns="http://example.com/ns">
  <Vendor><Id>1</Id><Name>V</Name></Vendor>
  <Descriptions><Devices>
    <Device><Type ProductCode="#x1">A</Type><Name LcId="1031">Gerät A</Name><Name LcId="1033">Device A</Name>
      <TxPdo Sm="3"><Index>#x1A00</Index><Name>In</Name>
        <Entry><Index>#x6000</Index><SubIndex>1</SubIndex><BitLen>8</BitLen><Name>x</Name><DataType>USINT</DataType></Entry>
      </TxPdo></Device>
    <Device><Type ProductCode="#x2">B</Type><Name>Device B</Name></Device>
  </Devices></Descriptions>
</EtherCATInfo>"""


def test_multi_device_and_namespace(tmp_path):
    f = tmp_path / "multi.xml"
    f.write_text(MULTI, encoding="utf-8")
    assert list_devices(str(f)) == ["Device A", "Device B"]
    assert parse_esi(str(f), 0)["device_name"] == "Device A"     # English name preferred
    assert parse_esi(str(f), 1)["product_code"] == "0x00000002"
    with pytest.raises(EsiError):
        parse_esi(str(f), 2)


def test_not_esi(tmp_path):
    f = tmp_path / "x.xml"
    f.write_text("<foo/>")
    with pytest.raises(EsiError):
        parse_esi(str(f))
    f.write_text("not xml")
    with pytest.raises(EsiError):
        parse_esi(str(f))


def test_fixed_pdo_partial_selection_rejected():
    esi = parse_esi(SERVO)
    sel = select_all(esi)
    sel["rx"]["0x1610"] = {0, 1}
    problems = check_selection(esi, sel)
    assert any("0x1610 is fixed" in p for p in problems)
    with pytest.raises(EsiError):
        build_json(DEFAULT_PROJECT, DEFAULT_SLAVE, esi, sel)


def test_exclude_conflict(tmp_path):
    xml = open(SERVO, encoding="iso-8859-1").read().replace("<Exclude>#x1601</Exclude>", "<Exclude>#x1610</Exclude>")
    f = tmp_path / "ex.xml"
    f.write_text(xml, encoding="iso-8859-1")
    esi = parse_esi(str(f))
    assert check_selection(esi, select_all(esi)) == ["PDO 0x1600 and 0x1610 exclude each other"]
    assert check_selection(esi, select_pdos(esi, ["0x1600", "0x1a00"])) == []


def test_build_json_shape():
    esi = parse_esi(SERVO)
    sel = select_pdos(esi, ["#x1600", "0x1A00"])
    sel["rx"]["0x1600"] = {0, 1}                     # Controlword, Target position only
    j = build_json(dict(DEFAULT_PROJECT, name="axis1"), dict(DEFAULT_SLAVE, dc=True, copies=2), esi, sel)
    assert j["ProjectInfo"][0]["Name"] == "axis1"
    assert j["ProjectInfo"][2]["DC"] is True
    assert j["SlaveInfo"][0]["copies"] == 2
    assert j["SlaveInfo"][0]["dcAssignActivate"] == "0x0300"
    rx = j["PDOMap"][0]["RxPDO"]
    assert [e["name"] for e in rx[0]["entries"]] == ["Controlword", "Target position"]
    assert rx[0]["entries"][1]["tableData"] == {"id": 1}
    assert [p["index"] for p in j["PDOMap"][0]["TxPDO"]] == ["0x1A00"]


def test_select_unknown_pdo():
    with pytest.raises(EsiError):
        select_pdos(parse_esi(SERVO), ["0x1234"])


def test_nothing_selected():
    esi = parse_esi(GATEWAY)
    with pytest.raises(EsiError):
        build_json(DEFAULT_PROJECT, DEFAULT_SLAVE, esi, {"rx": {}, "tx": {}})
