"""Command-line front-ends. Without arguments each tool opens its GUI."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .codegen import DEFAULT_CFG, CodegenError, generate_all, project_dir_name
from .esi import DEFAULT_PROJECT, DEFAULT_SLAVE, EsiError, build_json, list_devices, parse_esi, select_all, select_pdos


def _gui(module: str) -> int:
    try:
        import tkinter  # noqa: F401
    except ImportError:
        print("Tkinter is not installed (sudo apt install python3-tk). "
              "Use the command-line mode instead, see --help.", file=sys.stderr)
        return 1
    if module == "mapper":
        from .gui_mapper import main
    else:
        from .gui_codegen import main
    main()
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# esi_pdo_mapper
# ─────────────────────────────────────────────────────────────────────────────

def mapper_main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        return _gui("mapper")
    ap = argparse.ArgumentParser(
        prog="esi_pdo_mapper.py",
        description="ESI (.xml) -> PDO-mapping JSON. Run without arguments for the GUI.")
    ap.add_argument("esi", help="ESI file")
    ap.add_argument("-o", "--output", help="JSON file to write (default: print to stdout)")
    ap.add_argument("--list", action="store_true", help="show devices and PDOs, write nothing")
    ap.add_argument("--device", type=int, default=0, help="device index for multi-device ESI files")
    ap.add_argument("--pdo", action="append", metavar="INDEX",
                    help="keep only these PDOs (repeatable, e.g. --pdo 0x1600 --pdo 0x1A00); default: all")
    ap.add_argument("--name", help="project name (default: device name)")
    ap.add_argument("--pos", type=int, default=0, help="bus position of the first slave")
    ap.add_argument("--alias", type=int, default=0)
    ap.add_argument("--copies", type=int, default=1, help="number of identical slaves at pos, pos+1, ...")
    ap.add_argument("--master", type=int, default=0, help="master index")
    ap.add_argument("--dc", action="store_true", help="enable distributed clocks (SYNC0)")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)

    try:
        esi = parse_esi(a.esi, a.device)
        if a.list:
            devs = list_devices(a.esi)
            for i, d in enumerate(devs):
                print(f"{'*' if i == a.device else ' '} device {i}: {d}")
            print(f"vendor {esi['vendor_id']} {esi['vendor_name']}, product {esi['product_code']}, "
                  f"profile {esi['profile_no']}, DC assign {esi['dc_assign_activate']}")
            for side in ("rx", "tx"):
                for p in esi[f"{side}_pdos"]:
                    flags = (" fixed" if p["fixed"] else "") + (f" excludes {','.join(p['excludes'])}" if p["excludes"] else "")
                    print(f"  {side.upper()}PDO {p['index']} SM{p['sm']} {p['name']}{flags}")
                    for e in p["entries"]:
                        print(f"      {e['index']}:{int(e['subIndex']):02X} {e['bitLen']:>3} bit "
                              f"{e['dataType'] or '-':<6} {e['name'] or '(padding)'}")
            return 0
        sel = select_pdos(esi, a.pdo) if a.pdo else select_all(esi)
        if not a.pdo:
            # With all PDOs selected, drop the alternatives that exclude an earlier PDO.
            for side in ("rx", "tx"):
                taken = []
                for p in esi[f"{side}_pdos"]:
                    if any(x in taken for x in p["excludes"]):
                        sel[side].pop(p["index"], None)
                    else:
                        taken.append(p["index"])
        from .codegen import c_ident
        prj = dict(DEFAULT_PROJECT, name=a.name or c_ident(esi["device_name"], "ecat_project"),
                   prj_dir=os.path.dirname(os.path.abspath(a.output)) if a.output else os.getcwd())
        slave = dict(DEFAULT_SLAVE, pos=a.pos, alias=a.alias, copies=a.copies,
                     master_index=a.master, dc=a.dc)
        j = build_json(prj, slave, esi, sel)
    except (OSError, EsiError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    text = json.dumps(j, indent=2, ensure_ascii=False) + "\n"
    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(text)
        rx = sum(len(p["entries"]) for p in j["PDOMap"][0]["RxPDO"])
        tx = sum(len(p["entries"]) for p in j["PDOMap"][0]["TxPDO"])
        print(f"wrote {a.output}: {len(j['PDOMap'][0]['RxPDO'])} RxPDO ({rx} entries), "
              f"{len(j['PDOMap'][0]['TxPDO'])} TxPDO ({tx} entries)")
    else:
        sys.stdout.write(text)
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# ecat_codegen
# ─────────────────────────────────────────────────────────────────────────────

def codegen_main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        return _gui("codegen")
    ap = argparse.ArgumentParser(
        prog="ecat_codegen.py",
        description="PDO-mapping JSON -> IgH EtherCAT master C project. Run without arguments for the GUI.")
    ap.add_argument("json", help="mapping JSON from esi_pdo_mapper.py")
    ap.add_argument("-o", "--output", default=".", help="parent directory; the project goes into OUTPUT/<name>/")
    ap.add_argument("--ecat-dir", default=DEFAULT_CFG["ecat_dir"], help="IgH master prefix with include/ and lib/")
    ap.add_argument("--cycle-us", type=int, default=DEFAULT_CFG["cycle_ns"] // 1000, help="cycle time in µs")
    ap.add_argument("--rt-prio", type=int, default=DEFAULT_CFG["rt_prio"], help="SCHED_FIFO priority 1-99")
    ap.add_argument("--cpu", type=int, default=DEFAULT_CFG["cpu_affinity"], help="pin the RT thread to this CPU (-1 = no)")
    ap.add_argument("--warmup-s", type=int, default=DEFAULT_CFG["wakeup_time"], help="seconds before user_compute() starts")
    ap.add_argument("--print-ms", type=int, default=DEFAULT_CFG["print_interval_ms"], help="console print interval")
    ap.add_argument("--max-bad-cycles", type=int, default=DEFAULT_CFG["max_reconnect"],
                    help="exit after this many cycles without valid data (0 = keep waiting for reconnect)")
    ap.add_argument("-f", "--force", action="store_true", help="overwrite existing files")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)

    cfg = {"ecat_dir": a.ecat_dir, "cycle_ns": a.cycle_us * 1000, "rt_prio": a.rt_prio,
           "cpu_affinity": a.cpu, "wakeup_time": a.warmup_s, "print_interval_ms": a.print_ms,
           "max_reconnect": a.max_bad_cycles}
    try:
        with open(a.json, encoding="utf-8") as f:
            j = json.load(f)
        files = generate_all(cfg, j)
    except (OSError, ValueError, KeyError, CodegenError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    out_dir = os.path.join(os.path.expanduser(a.output), project_dir_name(j))
    existing = [fn for fn in files if os.path.exists(os.path.join(out_dir, fn))]
    if existing and not a.force:
        print(f"error: {out_dir} already has {', '.join(existing)}; use --force to overwrite", file=sys.stderr)
        return 1
    os.makedirs(out_dir, exist_ok=True)
    for fn, content in files.items():
        with open(os.path.join(out_dir, fn), "w", encoding="utf-8") as f:
            f.write(content)
    print(f"generated {len(files)} files in {out_dir}")
    print(f"build: cmake -S {out_dir} -B {out_dir}/build && cmake --build {out_dir}/build")
    return 0
