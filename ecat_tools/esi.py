"""EtherCAT ESI parsing and PDO-mapping JSON generation (no GUI dependencies)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Iterable


class EsiError(ValueError):
    """Raised for ESI files or selections that cannot be turned into a mapping."""


# ─────────────────────────────────────────────────────────────────────────────
# Number helpers
# ─────────────────────────────────────────────────────────────────────────────

def esi_int(text: str | None, default: int = 0) -> int:
    """Parse an ESI number: '#x1A00', '0x1A00' or decimal '402'."""
    if text is None:
        return default
    s = text.strip()
    if not s:
        return default
    if s[:2] in ("#x", "#X"):
        return int(s[2:], 16)
    return int(s, 0)


def hex_str(value: int, digits: int = 4) -> str:
    return f"0x{value:0{digits}X}"


# ─────────────────────────────────────────────────────────────────────────────
# XML helpers (namespace-agnostic)
# ─────────────────────────────────────────────────────────────────────────────

def _tag(el) -> str:
    return el.tag.split("}")[-1]


def _child(parent, name):
    if parent is None:
        return None
    for c in parent:
        if _tag(c) == name:
            return c
    return None


def _children(parent, name) -> list:
    if parent is None:
        return []
    return [c for c in parent if _tag(c) == name]


def _path(parent, *names):
    for n in names:
        parent = _child(parent, n)
        if parent is None:
            return None
    return parent


def _text(el, default: str = "") -> str:
    return el.text.strip() if el is not None and el.text else default


def _name(el) -> str:
    """Prefer the English <Name LcId="1033">, else the first <Name>."""
    names = _children(el, "Name")
    for n in names:
        if n.get("LcId") == "1033":
            return _text(n)
    return _text(names[0]) if names else ""


# ─────────────────────────────────────────────────────────────────────────────
# Parser
# ─────────────────────────────────────────────────────────────────────────────

def _parse_pdos(device, pdo_tag: str) -> list[dict]:
    pdos = []
    default_sm = 2 if pdo_tag == "RxPdo" else 3
    for el in _children(device, pdo_tag):
        try:
            sm = int(el.get("Sm", default_sm))
        except ValueError:
            sm = default_sm
        entries = []
        for ent in _children(el, "Entry"):
            index = esi_int(_text(_child(ent, "Index")), 0)
            entries.append({
                "index": hex_str(index),
                "subIndex": str(esi_int(_text(_child(ent, "SubIndex")), 0)),
                "name": _name(ent),
                "bitLen": esi_int(_text(_child(ent, "BitLen")), 0),
                "dataType": _text(_child(ent, "DataType")),
            })
        pdos.append({
            "index": hex_str(esi_int(_text(_child(el, "Index")))),
            "name": _name(el),
            "sm": sm,
            "fixed": el.get("Fixed", "0") in ("1", "true"),
            "mandatory": el.get("Mandatory", "0") in ("1", "true"),
            "excludes": [hex_str(esi_int(_text(x))) for x in _children(el, "Exclude")],
            "entries": entries,
        })
    return pdos


def list_devices(path: str) -> list[str]:
    """Names of all <Device> elements in an ESI file, in file order."""
    root = ET.parse(path).getroot()
    devices = _path(root, "Descriptions", "Devices")
    out = []
    for d in _children(devices, "Device"):
        out.append(_name(d) or _text(_child(d, "Type")) or "?")
    return out


def parse_esi(path: str, device_index: int = 0) -> dict:
    """Parse one device of an ESI XML file.

    Returns a dict with keys vendor_id, vendor_name, device_name, device_type,
    product_code, revision_no, profile_no, dc_assign_activate, rx_pdos, tx_pdos.
    Each PDO: {index, name, sm, fixed, mandatory, excludes, entries}; each entry:
    {index, subIndex, name, bitLen, dataType}. Padding entries have index 0x0000.
    """
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise EsiError(f"not a valid XML file: {e}") from e
    if _tag(root) != "EtherCATInfo":
        raise EsiError(f"root element is <{_tag(root)}>, expected <EtherCATInfo>")

    vendor = _child(root, "Vendor")
    devices = _children(_path(root, "Descriptions", "Devices"), "Device")
    if not devices:
        raise EsiError("no <Device> found under Descriptions/Devices")
    if not 0 <= device_index < len(devices):
        raise EsiError(f"device index {device_index} out of range (file has {len(devices)})")
    device = devices[device_index]

    type_el = _child(device, "Type")
    dc_assign = None
    opmodes = _children(_child(device, "Dc"), "OpMode")
    for om in opmodes:
        aa = _text(_child(om, "AssignActivate"))
        if aa and esi_int(aa):
            dc_assign = esi_int(aa)
            break

    return {
        "vendor_id": hex_str(esi_int(_text(_child(vendor, "Id"))), 8),
        "vendor_name": _name(vendor) if vendor is not None else "",
        "device_name": _name(device) or _text(type_el),
        "device_type": _text(type_el),
        "product_code": hex_str(esi_int(type_el.get("ProductCode") if type_el is not None else None), 8),
        "revision_no": hex_str(esi_int(type_el.get("RevisionNo") if type_el is not None else None), 8),
        "profile_no": esi_int(_text(_path(device, "Profile", "ProfileNo")), 0),
        "dc_assign_activate": hex_str(dc_assign) if dc_assign else None,
        "rx_pdos": _parse_pdos(device, "RxPdo"),
        "tx_pdos": _parse_pdos(device, "TxPdo"),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Selection → JSON
# ─────────────────────────────────────────────────────────────────────────────

def select_all(esi: dict) -> dict:
    """Selection that keeps every entry of every PDO."""
    return {
        "rx": {p["index"]: set(range(len(p["entries"]))) for p in esi["rx_pdos"]},
        "tx": {p["index"]: set(range(len(p["entries"]))) for p in esi["tx_pdos"]},
    }


def select_pdos(esi: dict, indices: Iterable[str]) -> dict:
    """Selection that keeps whole PDOs by index (e.g. ['0x1600', '0x1A00'])."""
    want = {hex_str(esi_int(i)) for i in indices}
    known = {p["index"] for p in esi["rx_pdos"] + esi["tx_pdos"]}
    missing = want - known
    if missing:
        raise EsiError(f"PDO(s) not in ESI: {', '.join(sorted(missing))}")
    return {
        "rx": {p["index"]: set(range(len(p["entries"]))) for p in esi["rx_pdos"] if p["index"] in want},
        "tx": {p["index"]: set(range(len(p["entries"]))) for p in esi["tx_pdos"] if p["index"] in want},
    }


def check_selection(esi: dict, sel: dict) -> list[str]:
    """Return a list of human-readable problems with a selection (empty = OK)."""
    problems = []
    for side in ("rx", "tx"):
        pdos = esi[f"{side}_pdos"]
        used = {p["index"] for p in pdos if sel[side].get(p["index"])}
        for p in pdos:
            if p["index"] not in used:
                continue
            for ex in p["excludes"]:
                if ex in used and p["index"] < ex:
                    problems.append(f"PDO {p['index']} and {ex} exclude each other")
            chosen = sel[side][p["index"]]
            if p["fixed"] and len(chosen) != len(p["entries"]):
                problems.append(f"PDO {p['index']} is fixed: select all of its entries or none")
    return problems


def _pdos_out(pdos: list[dict], sel: dict) -> list[dict]:
    out = []
    for pdo in pdos:
        chosen = sel.get(pdo["index"], set())
        entries = []
        for i, ent in enumerate(pdo["entries"]):
            if i in chosen:
                entries.append({
                    "index": ent["index"],
                    "subIndex": ent["subIndex"],
                    "dType": ent["dataType"],
                    "name": ent["name"],
                    "bitLength": ent["bitLen"],
                    "tableData": {"id": len(entries)},
                })
        # A PDO that only contains padding carries no data: drop it.
        if any(e["index"] != "0x0000" for e in entries):
            out.append({"index": pdo["index"], "name": pdo["name"], "sm": pdo["sm"], "entries": entries})
    return out


def build_json(project_cfg: dict, slave_cfg: dict, esi: dict, sel: dict) -> dict:
    """Build the mapping JSON consumed by the code generator.

    project_cfg: name, prj_dir, realtime, language
    slave_cfg:   master_index, slave_num, domain_num, family, alias, pos, copies,
                 dc_ref_clock, dc, use_master_time
    sel:         {"rx": {pdo_index: set(entry positions)}, "tx": {...}}
    """
    problems = check_selection(esi, sel)
    if problems:
        raise EsiError("; ".join(problems))
    rx = _pdos_out(esi["rx_pdos"], sel["rx"])
    tx = _pdos_out(esi["tx_pdos"], sel["tx"])
    if not rx and not tx:
        raise EsiError("nothing selected")

    slave = {
        "Family": int(slave_cfg["family"]),
        "alias": int(slave_cfg["alias"]),
        "pos": int(slave_cfg["pos"]),
        "copies": int(slave_cfg["copies"]),
        "vid": esi["vendor_id"],
        "proCode": esi["product_code"],
        "name": esi["device_name"],
    }
    if esi.get("dc_assign_activate"):
        slave["dcAssignActivate"] = esi["dc_assign_activate"]

    return {
        "ProjectInfo": [
            {
                "PrjDir": project_cfg["prj_dir"],
                "Name": project_cfg["name"],
                "Realtime": project_cfg["realtime"],
                "Language": project_cfg["language"],
            },
            {
                "MasterIndex": int(slave_cfg["master_index"]),
                "SlaveNum": int(slave_cfg["slave_num"]),
                "DomainNum": int(slave_cfg["domain_num"]),
            },
            {
                "DC": bool(slave_cfg["dc"]),
                "DCRefClock": int(slave_cfg["dc_ref_clock"]),
                "UseMasterTime": bool(slave_cfg["use_master_time"]),
            },
        ],
        "SlaveInfo": [slave],
        "PDOMap": [
            {
                "Family": int(slave_cfg["family"]),
                "Profile": esi["profile_no"],
                "RxPDO": rx,
                "TxPDO": tx,
            }
        ],
    }


DEFAULT_PROJECT = {"name": "", "prj_dir": ".", "realtime": "preempt-rt", "language": "c"}
DEFAULT_SLAVE = {
    "master_index": 0, "slave_num": 1, "domain_num": 1, "family": 0, "alias": 0,
    "pos": 0, "copies": 1, "dc_ref_clock": 0, "dc": False, "use_master_time": False,
}
