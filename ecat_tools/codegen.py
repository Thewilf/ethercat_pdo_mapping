"""Generate a buildable IgH EtherCAT master C project from a PDO-mapping JSON.

No GUI dependencies: usable from the Tk front-end, the command line and tests.
"""

from __future__ import annotations

import datetime
import keyword
import re
import unicodedata

from .esi import esi_int

# ─────────────────────────────────────────────────────────────────────────────
# Data types
# ─────────────────────────────────────────────────────────────────────────────

# kind → (C type, bits, read macro, write macro, printf format, printf cast)
KINDS = {
    "BIT":   ("uint8_t",  1,  "EC_READ_BIT",   "EC_WRITE_BIT",   "%u",        "(unsigned)"),
    "U8":    ("uint8_t",  8,  "EC_READ_U8",    "EC_WRITE_U8",    "0x%02X",    "(unsigned)"),
    "S8":    ("int8_t",   8,  "EC_READ_S8",    "EC_WRITE_S8",    "%d",        "(int)"),
    "U16":   ("uint16_t", 16, "EC_READ_U16",   "EC_WRITE_U16",   "0x%04X",    "(unsigned)"),
    "S16":   ("int16_t",  16, "EC_READ_S16",   "EC_WRITE_S16",   "%d",        "(int)"),
    "U32":   ("uint32_t", 32, "EC_READ_U32",   "EC_WRITE_U32",   "0x%08X",    "(unsigned)"),
    "S32":   ("int32_t",  32, "EC_READ_S32",   "EC_WRITE_S32",   "%d",        "(int)"),
    "U64":   ("uint64_t", 64, "EC_READ_U64",   "EC_WRITE_U64",   "0x%016llX", "(unsigned long long)"),
    "S64":   ("int64_t",  64, "EC_READ_S64",   "EC_WRITE_S64",   "%lld",      "(long long)"),
    "REAL":  ("float",    32, "EC_READ_REAL",  "EC_WRITE_REAL",  "%.4f",      "(double)"),
    "LREAL": ("double",   64, "EC_READ_LREAL", "EC_WRITE_LREAL", "%.4f",      "(double)"),
}

DTYPE_KIND = {
    "BOOL": "BIT", "BIT": "BIT", "BIT1": "BIT",
    "USINT": "U8", "BYTE": "U8", "SINT": "S8",
    "UINT": "U16", "WORD": "U16", "INT": "S16",
    "UDINT": "U32", "DWORD": "U32", "DINT": "S32",
    "ULINT": "U64", "LWORD": "U64", "LINT": "S64",
    "REAL": "REAL", "LREAL": "LREAL",
}

BITS_KIND = {1: "BIT", 8: "U8", 16: "U16", 32: "U32", 64: "U64"}


class CodegenError(ValueError):
    pass


def entry_kind(dtype: str, bits: int, where: str = "") -> str:
    """Pick the access kind for an entry from its data type and bit length."""
    kind = DTYPE_KIND.get((dtype or "").strip().upper())
    if kind and KINDS[kind][1] == bits:
        return kind
    if bits in BITS_KIND and not kind:
        return BITS_KIND[bits]          # unknown type name, known width
    raise CodegenError(
        f"{where}: data type '{dtype}' with {bits} bit(s) is not supported "
        f"(supported: 1-bit BOOL/BIT, 8/16/32/64-bit integers, REAL, LREAL)")


# ─────────────────────────────────────────────────────────────────────────────
# Identifiers
# ─────────────────────────────────────────────────────────────────────────────

C_KEYWORDS = set("""auto break case char const continue default do double else enum extern
float for goto if inline int long register restrict return short signed sizeof static
struct switch typedef union unsigned void volatile while bool true false main""".split())


def c_ident(name: str, fallback: str = "x") -> str:
    """Turn any ESI name into a valid C identifier: 'Target position' → 'Target_position'."""
    s = (name or "").replace("đ", "d").replace("Đ", "D")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[^0-9A-Za-z_]+", "_", s.strip()).strip("_")
    s = re.sub(r"_+", "_", s)
    if not s:
        s = fallback
    if s[0].isdigit():
        s = "_" + s
    if s in C_KEYWORDS or keyword.iskeyword(s):
        s += "_"
    return s


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        k = seen.get(n, 0)
        seen[n] = k + 1
        out.append(n if k == 0 else f"{n}_{k + 1}")
    return out


# ─────────────────────────────────────────────────────────────────────────────
# JSON → model
# ─────────────────────────────────────────────────────────────────────────────

def _pdo_model(p: dict, direction: str) -> dict:
    pidx = esi_int(str(p["index"]))
    entries = []
    for e in p["entries"]:
        idx = esi_int(str(e["index"]))
        sub = esi_int(str(e.get("subIndex", "0")))
        bits = int(e["bitLength"])
        pad = idx == 0
        where = f"PDO 0x{pidx:04X} entry 0x{idx:04X}:{sub:02X} '{e.get('name', '')}'"
        entries.append({
            "index": idx, "sub": sub, "bits": bits, "padding": pad,
            "name": e.get("name", ""), "dtype": e.get("dType", ""),
            "kind": None if pad else entry_kind(e.get("dType", ""), bits, where),
        })
    names = _unique([c_ident(e["name"], f"e{e['index']:04X}_{e['sub']}") for e in entries if not e["padding"]])
    it = iter(names)
    for e in entries:
        e["ident"] = None if e["padding"] else next(it)
    return {
        "index": pidx, "hex": f"{pidx:04X}", "hexl": f"{pidx:04x}", "name": p.get("name", ""),
        "sm": int(p["sm"]), "dir": direction, "entries": entries,
        "data": [e for e in entries if not e["padding"]],
    }


def build_model(j: dict, cfg: dict) -> dict:
    pi = j["ProjectInfo"]
    sl = j["SlaveInfo"][0]
    pm = j["PDOMap"][0]
    # PDOs of the same SM must be contiguous for the sync-manager table.
    rx = sorted((_pdo_model(p, "rx") for p in pm.get("RxPDO", [])), key=lambda p: p["sm"])
    tx = sorted((_pdo_model(p, "tx") for p in pm.get("TxPDO", [])), key=lambda p: p["sm"])
    if not rx and not tx:
        raise CodegenError("the JSON has no RxPDO or TxPDO")
    sms = {}
    for p in rx + tx:
        if sms.setdefault(p["sm"], p["dir"]) != p["dir"]:
            raise CodegenError(f"SM{p['sm']} carries both RxPDOs and TxPDOs")
    copies = int(sl.get("copies", 1))
    if copies < 1:
        raise CodegenError("copies must be >= 1")
    dc = pi[2] if len(pi) > 2 else {}
    dc_ref = int(dc.get("DCRefClock", 0))
    if dc.get("DC") and not 0 <= dc_ref < copies:
        raise CodegenError(f"DCRefClock {dc_ref} must be the index of one of the {copies} slave copies")
    return {
        "prj": c_ident(pi[0]["Name"], "ecat_project"),
        "prj_title": pi[0]["Name"],
        "device": sl["name"],
        "dev": c_ident(sl["name"], "device"),
        "fam": int(sl.get("Family", 0)),
        "alias": int(sl.get("alias", 0)),
        "pos": int(sl.get("pos", 0)),
        "copies": copies,
        "vid": esi_int(str(sl["vid"])),
        "pco": esi_int(str(sl["proCode"])),
        "master": int(pi[1].get("MasterIndex", 0)) if len(pi) > 1 else 0,
        "dc": bool(dc.get("DC", False)),
        "dc_ref": dc_ref,
        "dc_assign": esi_int(str(sl.get("dcAssignActivate", "0x0300"))),
        "profile": int(pm.get("Profile", 0) or 0),
        "rx": rx, "tx": tx,
        "cfg": normalize_cfg(cfg),
    }


DEFAULT_CFG = {
    "ecat_dir": "/opt/etherlab",
    "cycle_ns": 1_000_000,
    "rt_prio": 80,
    "cpu_affinity": -1,
    "wakeup_time": 3,
    "print_interval_ms": 500,
    "max_reconnect": 0,
}


def normalize_cfg(cfg: dict | None) -> dict:
    out = dict(DEFAULT_CFG)
    for k, v in (cfg or {}).items():
        if k in ("ecat_inc", "ecat_lib"):          # old GUI keys
            if k == "ecat_inc" and str(v).endswith("/include"):
                out["ecat_dir"] = str(v)[: -len("/include")] or "/"
            continue
        out[k] = v
    for k in ("cycle_ns", "rt_prio", "cpu_affinity", "wakeup_time", "print_interval_ms", "max_reconnect"):
        try:
            out[k] = int(out[k])
        except (TypeError, ValueError):
            raise CodegenError(f"setting '{k}' must be an integer, got {out[k]!r}") from None
    if out["cycle_ns"] < 50_000:
        raise CodegenError("cycle_ns must be at least 50000 (50 µs)")
    if not 1 <= out["rt_prio"] <= 99:
        raise CodegenError("rt_prio must be between 1 and 99")
    if out["print_interval_ms"] < 10:
        raise CodegenError("print_interval_ms must be at least 10")
    return out


# ─────────────────────────────────────────────────────────────────────────────
# File generators
# ─────────────────────────────────────────────────────────────────────────────

def _header(m: dict) -> str:
    return (f"/* Auto-generated by ecat_codegen.py on {datetime.date.today().isoformat()}\n"
            f" * Device : {m['device']}  (VID 0x{m['vid']:08X}, product 0x{m['pco']:08X})\n"
            f" * Regenerate from the JSON mapping instead of editing by hand.\n */\n")


def _guard(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_H_"


CPP_OPEN = '#ifdef __cplusplus\nextern "C" {\n#endif\n'
CPP_CLOSE = '#ifdef __cplusplus\n}\n#endif\n'


def gen_cmake(m: dict) -> str:
    prj = m["prj"]
    return f"""\
cmake_minimum_required(VERSION 3.10)
project({prj} C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()
add_compile_options(-Wall -Wextra)

# IgH EtherCAT master: ecrt.h + libethercat. Override with -DETHERLAB_DIR=/path
set(ETHERLAB_DIR "{m['cfg']['ecat_dir']}" CACHE PATH "IgH EtherCAT master install prefix")
# Look in ETHERLAB_DIR first, then in the system paths (/usr/local, /usr).
find_path(ECRT_INCLUDE_DIR ecrt.h PATHS ${{ETHERLAB_DIR}}/include NO_DEFAULT_PATH)
find_path(ECRT_INCLUDE_DIR ecrt.h)
find_library(ETHERCAT_LIBRARY ethercat PATHS ${{ETHERLAB_DIR}}/lib ${{ETHERLAB_DIR}}/lib64 NO_DEFAULT_PATH)
find_library(ETHERCAT_LIBRARY ethercat)
if(NOT ECRT_INCLUDE_DIR OR NOT ETHERCAT_LIBRARY)
  message(FATAL_ERROR "IgH EtherCAT master not found. Set -DETHERLAB_DIR=<prefix with include/ecrt.h and lib/libethercat.so>")
endif()
message(STATUS "IgH EtherCAT master: ${{ECRT_INCLUDE_DIR}}/ecrt.h, ${{ETHERCAT_LIBRARY}}")
get_filename_component(ETHERCAT_LIBRARY_DIR ${{ETHERCAT_LIBRARY}} DIRECTORY)

find_package(Threads REQUIRED)

add_executable({prj}
    main.c
    {prj}.c
    {prj}_pdo.c
    cia402_servo.c
)
target_compile_definitions({prj} PRIVATE _GNU_SOURCE)
target_include_directories({prj} PRIVATE ${{ECRT_INCLUDE_DIR}})
target_link_libraries({prj} PRIVATE ${{ETHERCAT_LIBRARY}} Threads::Threads m)
set_target_properties({prj} PROPERTIES BUILD_RPATH "${{ETHERCAT_LIBRARY_DIR}}")

install(TARGETS {prj} DESTINATION bin)
"""


def gen_pdo_h(m: dict) -> str:
    g = _guard(m["prj"] + "_pdo")
    return f"""{_header(m)}
#ifndef {g}
#define {g}

#include "ecrt.h"

{CPP_OPEN}
/* PDO configuration shared by every copy of the slave */
extern ec_pdo_entry_info_t slave_0_pdo_entries[];
extern ec_pdo_info_t       slave_0_pdos[];
extern ec_sync_info_t      slave_0_syncs[];
{CPP_CLOSE}
#endif /* {g} */
"""


def gen_pdo_c(m: dict) -> str:
    L = [_header(m), f'#include "{m["prj"]}_pdo.h"\n', "ec_pdo_entry_info_t slave_0_pdo_entries[] = {"]
    pdos = m["rx"] + m["tx"]
    for p in pdos:
        for e in p["entries"]:
            note = "padding" if e["padding"] else e["name"]
            L.append(f"\t{{0x{e['index']:04X}, 0x{e['sub']:02X}, {e['bits']}}}, /* {note} */")
    L.append("};\n")
    L.append("ec_pdo_info_t slave_0_pdos[] = {")
    off = 0
    for p in pdos:
        n = len(p["entries"])
        L.append(f"\t{{0x{p['index']:04X}, {n}, slave_0_pdo_entries + {off}}}, /* {p['name']} */")
        off += n
    L.append("};\n")
    L.append("ec_sync_info_t slave_0_syncs[] = {")
    L.append("\t{0, EC_DIR_OUTPUT, 0, NULL, EC_WD_DISABLE},")
    L.append("\t{1, EC_DIR_INPUT,  0, NULL, EC_WD_DISABLE},")
    i = 0
    while i < len(pdos):
        sm = pdos[i]["sm"]
        n = 1
        while i + n < len(pdos) and pdos[i + n]["sm"] == sm:
            n += 1
        out = pdos[i]["dir"] == "rx"
        d = "EC_DIR_OUTPUT" if out else "EC_DIR_INPUT "
        wd = "EC_WD_ENABLE" if out else "EC_WD_DISABLE"
        L.append(f"\t{{{sm}, {d}, {n}, slave_0_pdos + {i}, {wd}}},")
        i += n
    L.append("\t{0xff, EC_DIR_INVALID, 0, NULL, EC_WD_DEFAULT}")
    L.append("};")
    return "\n".join(L) + "\n"


def _struct_name(m, p):
    side = "RxPDO" if p["dir"] == "rx" else "TxPDO"
    return f"F{m['fam']}_{side}_{p['hex']}_t"


def _member(p):
    return ("mO_" if p["dir"] == "rx" else "mI_") + p["hexl"]


def gen_main_h(m: dict) -> str:
    fam, cfg = m["fam"], m["cfg"]
    L = [_header(m), "#ifndef MAIN_H_", "#define MAIN_H_\n",
         "#include <stdint.h>\n#include <stdbool.h>\n#include <time.h>\n",
         f'#include "{m["prj"]}_pdo.h"\n', CPP_OPEN,
         "#define NSEC_PER_SEC   1000000000L",
         f"#define CYCLE_NS       {cfg['cycle_ns']}u",
         f"#define WAKEUP_TIME_S  {cfg['wakeup_time']}",
         f"#define MAX_RECONNECT  {cfg['max_reconnect']}u  /* bad cycles before giving up, 0 = wait forever */\n"]
    for p in m["rx"] + m["tx"]:
        arrow = "master -> slave" if p["dir"] == "rx" else "slave -> master"
        L.append(f"/* 0x{p['hex']} {p['name']} ({arrow}) */")
        L.append("typedef struct {")
        for e in p["data"]:
            L.append(f"\t{KINDS[e['kind']][0]:<9} {e['ident']};  /* 0x{e['index']:04X}:{e['sub']:02X} {e['name']} */")
        if not p["data"]:
            L.append("\tuint8_t _unused;")
        L.append(f"}} {_struct_name(m, p)};\n")
    L.append(f"#define NUM_OF_F{fam}_SLAVES  ({m['copies']})\n")
    L.append("typedef struct {")
    for p in m["rx"] + m["tx"]:
        L.append(f"\t{_struct_name(m, p):<26} {_member(p)};")
    L.append(f"}} F{fam}_{m['dev']}_dev_t;\n")
    L.append("/* Process image of every slave copy, refreshed each cycle: */")
    L.append("/*   mO_xxxx = outputs you write, mI_xxxx = inputs you read  */")
    L.append(f"extern F{fam}_{m['dev']}_dev_t f{fam}_ecat_dev[NUM_OF_F{fam}_SLAVES];\n")
    L.append("""static inline void timespec_add_ns(struct timespec *ts, long ns) {
    ts->tv_nsec += ns;
    while (ts->tv_nsec >= NSEC_PER_SEC) { ts->tv_nsec -= NSEC_PER_SEC; ts->tv_sec++; }
}
static inline int64_t timespec_diff_ns(const struct timespec *a, const struct timespec *b) {
    return (int64_t)(b->tv_sec - a->tv_sec) * NSEC_PER_SEC + (b->tv_nsec - a->tv_nsec);
}
static inline uint64_t timespec_to_ns(const struct timespec *ts) {
    return (uint64_t)ts->tv_sec * NSEC_PER_SEC + (uint64_t)ts->tv_nsec;
}
""")
    L.append(CPP_CLOSE)
    L.append("#endif /* MAIN_H_ */")
    return "\n".join(L) + "\n"


def gen_ecat_h(m: dict) -> str:
    g = _guard(m["prj"])
    fam = m["fam"]
    L = [_header(m), f"#ifndef {g}", f"#define {g}\n",
         "#include <stdint.h>\n#include \"ecrt.h\"\n#include \"main.h\"\n", CPP_OPEN,
         f"#define NUM_OF_SLAVES  NUM_OF_F{fam}_SLAVES\n"]
    for p in m["rx"] + m["tx"]:
        L.append("typedef struct {")
        for e in p["data"]:
            L.append(f"\tunsigned int {e['ident']};")
        if not p["data"]:
            L.append("\tunsigned int _unused;")
        L.append(f"}} f{fam}_{p['hexl']}_off;")
    L.append("")
    L.append("""/* Link / bus state, updated by the cyclic task */
typedef struct {
    bool         link_up;
    unsigned int slaves_responding;
    unsigned int al_states;          /* OR of AL states: 1 INIT, 2 PREOP, 4 SAFEOP, 8 OP */
    unsigned int wc_state;           /* EC_WC_ZERO / EC_WC_INCOMPLETE / EC_WC_COMPLETE */
    uint32_t     bad_cycles;         /* consecutive cycles without complete data */
    uint32_t     outages;            /* number of disconnects seen */
    uint32_t     domain_errors;      /* total cycles with incomplete working counter */
} ecat_status_t;

int  ecat_system_init(uint32_t cycle_ns);
/* One process-data cycle. now_ns: CLOCK_MONOTONIC time of this cycle.
 * Returns 0 when data is complete, 1 while waiting for the bus/slave,
 * -1 when MAX_RECONNECT bad cycles were exceeded. */
int  ecat_system_rtx_process(uint64_t now_ns);
void ecat_system_release(void);
const ecat_status_t *ecat_status(void);
uint32_t get_domain_rtx_err_count(void);

/* SDO access (blocking, call outside the real-time loop) */
int readSdo_u8 (uint16_t pos, uint16_t idx, uint8_t sub, uint8_t  *out);
int readSdo_u16(uint16_t pos, uint16_t idx, uint8_t sub, uint16_t *out);
int readSdo_u32(uint16_t pos, uint16_t idx, uint8_t sub, uint32_t *out);
int writeSdo_u8 (uint16_t pos, uint16_t idx, uint8_t sub, uint8_t  *in);
int writeSdo_u16(uint16_t pos, uint16_t idx, uint8_t sub, uint16_t *in);
int writeSdo_u32(uint16_t pos, uint16_t idx, uint8_t sub, uint32_t *in);
""")
    L.append(CPP_CLOSE)
    L.append(f"#endif /* {g} */")
    return "\n".join(L) + "\n"


def gen_ecat_c(m: dict) -> str:
    fam, n = m["fam"], m["copies"]
    vid, pco = f"0x{m['vid']:08X}", f"0x{m['pco']:08X}"
    L = [_header(m), "#include <stdio.h>\n#include <string.h>", f'#include "{m["prj"]}.h"\n']
    L.append(f"#define SLAVE_ALIAS   {m['alias']}")
    L.append(f"#define SLAVE_POS     {m['pos']}   /* copy i sits at position SLAVE_POS + i */")
    L.append(f"#define SLAVE_ID      {vid}, {pco}\n")
    L.append("static ec_master_t       *master = NULL;")
    L.append("static ec_domain_t       *domain = NULL;")
    L.append("static uint8_t           *pd = NULL;")
    L.append("static ec_slave_config_t *sc[NUM_OF_SLAVES];")
    L.append("static ec_master_state_t  master_state;")
    L.append("static ec_domain_state_t  domain_state;")
    L.append("static ecat_status_t      status;\n")
    for p in m["rx"] + m["tx"]:
        L.append(f"static f{fam}_{p['hexl']}_off off_{p['hexl']}_byte[NUM_OF_SLAVES], off_{p['hexl']}_bit[NUM_OF_SLAVES];")
    L.append(f"\nF{fam}_{m['dev']}_dev_t f{fam}_ecat_dev[NUM_OF_F{fam}_SLAVES];\n")

    L.append("static ec_pdo_entry_reg_t domain_regs[] = {")
    for i in range(n):
        for p in m["rx"] + m["tx"]:
            for e in p["data"]:
                L.append(f"\t{{SLAVE_ALIAS, SLAVE_POS + {i}, SLAVE_ID, 0x{e['index']:04X}, 0x{e['sub']:02X},"
                         f" &off_{p['hexl']}_byte[{i}].{e['ident']}, &off_{p['hexl']}_bit[{i}].{e['ident']}}},")
    L.append("\t{0}")
    L.append("};\n")

    dc_cfg = ""
    if m["dc"]:
        dc_cfg = f"""
        /* Distributed clocks: SYNC0 every cycle, shifted by half a cycle */
        ecrt_slave_config_dc(sc[i], 0x{m['dc_assign']:04X}, cycle_ns, cycle_ns / 2, 0, 0);"""
    dc_ref = ""
    dc_activate = ""
    dc_cycle = ""
    if m["dc"]:
        dc_ref = f"""
    if (ecrt_master_select_reference_clock(master, sc[{m['dc_ref']}])) {{
        fprintf(stderr, "[ECAT] select_reference_clock failed\\n"); return -1;
    }}"""
        dc_activate = """
    {   /* the application time must be set before activation when DC is used */
        struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
        ecrt_master_application_time(master, timespec_to_ns(&t));
    }"""
        dc_cycle = """
    /* Distributed clocks */
    ecrt_master_application_time(master, now_ns);
    ecrt_master_sync_reference_clock(master);
    ecrt_master_sync_slave_clocks(master);
"""

    L.append(f"""int ecat_system_init(uint32_t cycle_ns)
{{
    int i;
    (void)cycle_ns;
    master = ecrt_request_master({m['master']});
    if (!master) {{
        fprintf(stderr, "[ECAT] cannot request master {m['master']}: is the EtherCAT master service running?\\n");
        return -1;
    }}
    domain = ecrt_master_create_domain(master);
    if (!domain) {{ fprintf(stderr, "[ECAT] create_domain failed\\n"); return -1; }}

    for (i = 0; i < NUM_OF_SLAVES; ++i) {{
        sc[i] = ecrt_master_slave_config(master, SLAVE_ALIAS, SLAVE_POS + i, SLAVE_ID);
        if (!sc[i]) {{
            fprintf(stderr, "[ECAT] slave_config failed for slave %d (wrong VID/product code at that position?)\\n", i);
            return -1;
        }}
        if (ecrt_slave_config_pdos(sc[i], EC_END, slave_0_syncs)) {{
            fprintf(stderr, "[ECAT] PDO configuration failed for slave %d\\n", i);
            return -1;
        }}{dc_cfg}
        /* Put SDO start-up parameters here, e.g.:
         * ecrt_slave_config_sdo8(sc[i], 0x6060, 0x00, 8);   // CSP mode */
    }}{dc_ref}

    if (ecrt_domain_reg_pdo_entry_list(domain, domain_regs)) {{
        fprintf(stderr, "[ECAT] PDO entry registration failed\\n"); return -1;
    }}{dc_activate}
    if (ecrt_master_activate(master)) {{
        fprintf(stderr, "[ECAT] master activation failed\\n"); return -1;
    }}
    pd = ecrt_domain_data(domain);
    if (!pd) {{ fprintf(stderr, "[ECAT] domain data is NULL\\n"); return -1; }}

    memset(&status, 0, sizeof(status));
    printf("[ECAT] master {m['master']} active, %d slave(s) VID={vid} product={pco}, domain %zu bytes\\n",
           NUM_OF_SLAVES, ecrt_domain_size(domain));
    return 0;
}}

void ecat_system_release(void)
{{
    if (master) {{
        ecrt_release_master(master);
        master = NULL;
    }}
}}

const ecat_status_t *ecat_status(void) {{ return &status; }}
uint32_t get_domain_rtx_err_count(void) {{ return status.domain_errors; }}

/* Called every cycle; only prints on state changes. */
static void update_status(void)
{{
    ec_master_state_t ms;
    ec_domain_state_t ds;

    ecrt_master_state(master, &ms);
    ecrt_domain_state(domain, &ds);

    if (ms.link_up != master_state.link_up) {{
        fprintf(stderr, "[ECAT] link %s\\n", ms.link_up ? "UP" : "DOWN (cable unplugged or device off)");
        if (!ms.link_up) status.outages++;
    }}
    if (ms.slaves_responding != master_state.slaves_responding)
        fprintf(stderr, "[ECAT] %u slave(s) responding\\n", ms.slaves_responding);
    if (ms.al_states != master_state.al_states)
        fprintf(stderr, "[ECAT] AL states: 0x%02X\\n", ms.al_states);
    if (ds.wc_state != domain_state.wc_state)
        fprintf(stderr, "[ECAT] domain working counter %u (%s)\\n", ds.working_counter,
                ds.wc_state == EC_WC_COMPLETE ? "complete" :
                ds.wc_state == EC_WC_INCOMPLETE ? "incomplete" : "zero");
    master_state = ms;
    domain_state = ds;

    status.link_up = ms.link_up;
    status.slaves_responding = ms.slaves_responding;
    status.al_states = ms.al_states;
    status.wc_state = ds.wc_state;
}}

int ecat_system_rtx_process(uint64_t now_ns)
{{
    int i, rc;

    ecrt_master_receive(master);
    ecrt_domain_process(domain);
    update_status();

    if (status.wc_state == EC_WC_COMPLETE) {{
        if (status.bad_cycles && status.outages)
            fprintf(stderr, "[ECAT] data complete again after %u bad cycles\\n", status.bad_cycles);
        status.bad_cycles = 0;
        rc = 0;
    }} else {{
        /* Slave gone or not in OP yet. Keep cycling: the master re-scans the
         * bus and brings a reconnected slave back to OP by itself. */
        status.bad_cycles++;
        status.domain_errors++;
        rc = (MAX_RECONNECT && status.bad_cycles > MAX_RECONNECT) ? -1 : 1;
    }}

    for (i = 0; i < NUM_OF_SLAVES; ++i) {{""")
    for p in m["tx"]:
        for e in p["data"]:
            k = KINDS[e["kind"]]
            src = f"pd + off_{p['hexl']}_byte[i].{e['ident']}"
            rd = (f"{k[2]}({src}, off_{p['hexl']}_bit[i].{e['ident']})" if e["kind"] == "BIT"
                  else f"{k[2]}({src})")
            L.append(f"        f{fam}_ecat_dev[i].{_member(p)}.{e['ident']} = {rd};")
    for p in m["rx"]:
        for e in p["data"]:
            k = KINDS[e["kind"]]
            dst = f"pd + off_{p['hexl']}_byte[i].{e['ident']}"
            val = f"f{fam}_ecat_dev[i].{_member(p)}.{e['ident']}"
            wr = (f"{k[3]}({dst}, off_{p['hexl']}_bit[i].{e['ident']}, {val});" if e["kind"] == "BIT"
                  else f"{k[3]}({dst}, {val});")
            L.append(f"        {wr}")
    L.append(f"""    }}
{dc_cycle}
    ecrt_domain_queue(domain);
    ecrt_master_send(master);
    {"(void)now_ns;" if not m["dc"] else ""}
    return rc;
}}
""")
    for name, ct, sz in (("u8", "uint8_t", 1), ("u16", "uint16_t", 2), ("u32", "uint32_t", 4)):
        L.append(f"""int readSdo_{name}(uint16_t pos, uint16_t idx, uint8_t sub, {ct} *out)
{{
    size_t size = 0; uint32_t abort_code = 0;
    int r = ecrt_master_sdo_upload(master, pos, idx, sub, (uint8_t *)out, {sz}, &size, &abort_code);
    if (r) fprintf(stderr, "[SDO] read 0x%04X:%02X failed (%d, abort 0x%08X)\\n", idx, sub, r, abort_code);
    return r;
}}

int writeSdo_{name}(uint16_t pos, uint16_t idx, uint8_t sub, {ct} *in)
{{
    uint32_t abort_code = 0;
    int r = ecrt_master_sdo_download(master, pos, idx, sub, (uint8_t *)in, {sz}, &abort_code);
    if (r) fprintf(stderr, "[SDO] write 0x%04X:%02X failed (%d, abort 0x%08X)\\n", idx, sub, r, abort_code);
    return r;
}}
""")
    return "\n".join(L)


def gen_main_c(m: dict) -> str:
    fam, cfg = m["fam"], m["cfg"]
    prints = []
    for p in m["tx"]:
        prints.append(f'            printf("  [%d] 0x{p["hex"]} {p["name"]}:", i);')
        for e in p["data"]:
            k = KINDS[e["kind"]]
            prints.append(f'            printf(" {e["ident"]}={k[4]}", {k[5]}f{fam}_ecat_dev[i].{_member(p)}.{e["ident"]});')
        prints.append('            printf("\\n");')
    prints = "\n".join(prints) if prints else '            (void)i;'
    profile_note = ""
    if m["profile"] == 402:
        profile_note = """
    /* CiA 402 drive: see cia402_servo.h. Example for one axis:
     *   uint16_t cw;
     *   ServoOn_GetCtrlWrd(f0_ecat_dev[0].mI_1a00.Statusword, &cw);
     *   f0_ecat_dev[0].mO_1600.Controlword = cw; */"""
    return f"""{_header(m)}
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "main.h"
#include "{m['prj']}.h"
#include "cia402_servo.h"

#define RT_PRIORITY        {cfg['rt_prio']}
#define CPU_AFFINITY       {cfg['cpu_affinity']}   /* -1 = do not pin */
#define PRINT_INTERVAL_MS  {cfg['print_interval_ms']}
#define THREAD_STACK_SIZE  (512 * 1024)

static volatile sig_atomic_t run = 1;
static int  quiet = 0;
static int  exit_code = EXIT_SUCCESS;
static bool sys_ready = false;

/* timing statistics (written by the RT thread, read by the print thread) */
static volatile long cycle_us, cycle_worst_us, exec_us, exec_worst_us;

/* ── Application logic: called once per cycle, after inputs were read ── */
static void user_compute(void)
{{
    if (!sys_ready)
        return;
    /* Read  f{fam}_ecat_dev[i].mI_xxxx.<entry>  (inputs from the slave)
     * Write f{fam}_ecat_dev[i].mO_xxxx.<entry>  (outputs, sent next cycle) */{profile_note}
}}

static void *ecat_thread(void *arg)
{{
    struct timespec next, now, prev = {{0, 0}}, done;
    uint64_t cycles = 0;
    const uint64_t warmup = (uint64_t)WAKEUP_TIME_S * (NSEC_PER_SEC / CYCLE_NS);
    (void)arg;

    clock_gettime(CLOCK_MONOTONIC, &next);
    while (run) {{
        timespec_add_ns(&next, CYCLE_NS);
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
        clock_gettime(CLOCK_MONOTONIC, &now);

        int rc = ecat_system_rtx_process(timespec_to_ns(&now));
        if (rc < 0) {{
            fprintf(stderr, "[MAIN] no valid data for %u cycles, giving up\\n", MAX_RECONNECT);
            exit_code = EXIT_FAILURE;
            run = 0;
            break;
        }}
        if (!sys_ready && ++cycles >= warmup)
            sys_ready = true;
        user_compute();

        clock_gettime(CLOCK_MONOTONIC, &done);
        long c = prev.tv_sec ? (long)(timespec_diff_ns(&prev, &now) / 1000) : 0;
        long e = (long)(timespec_diff_ns(&now, &done) / 1000);
        prev = now;
        cycle_us = c; exec_us = e;
        if (sys_ready) {{
            if (c > cycle_worst_us) cycle_worst_us = c;
            if (e > exec_worst_us)  exec_worst_us = e;
        }}
    }}
    return NULL;
}}

static void *print_thread(void *arg)
{{
    struct timespec next;
    unsigned long ticks = 0;
    (void)arg;
    clock_gettime(CLOCK_MONOTONIC, &next);
    while (run) {{
        timespec_add_ns(&next, PRINT_INTERVAL_MS * 1000000L);
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
        if (quiet || !run)
            continue;
        ticks++;
        const ecat_status_t *st = ecat_status();
        printf("\\nt=%.1f s  cycle %ld us (worst %ld)  exec %ld us (worst %ld)  link %s  slaves %u  WC %s  bad cycles %u\\n",
               ticks * PRINT_INTERVAL_MS / 1000.0, cycle_us, cycle_worst_us, exec_us, exec_worst_us,
               st->link_up ? "up" : "DOWN", st->slaves_responding,
               st->wc_state == EC_WC_COMPLETE ? "ok" : "incomplete", st->bad_cycles);
        for (int i = 0; i < NUM_OF_F{fam}_SLAVES; ++i) {{
{prints}
        }}
        fflush(stdout);
    }}
    return NULL;
}}

static void on_signal(int sig) {{ (void)sig; run = 0; }}

static void usage(const char *prog)
{{
    printf("Usage: %s [-t seconds] [-q]\\n"
           "  -t N   stop after N seconds (default: run until Ctrl+C)\\n"
           "  -q     do not print process data\\n", prog);
}}

int main(int argc, char **argv)
{{
    int opt, seconds = 0;
    pthread_t rt_task, out_task;
    pthread_attr_t attr;
    struct sched_param sp = {{ .sched_priority = RT_PRIORITY }};

    while ((opt = getopt(argc, argv, "t:qh")) != -1) {{
        switch (opt) {{
        case 't': seconds = atoi(optarg); break;
        case 'q': quiet = 1; break;
        default:  usage(argv[0]); return opt == 'h' ? EXIT_SUCCESS : EXIT_FAILURE;
        }}
    }}

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    if (mlockall(MCL_CURRENT | MCL_FUTURE))
        perror("[MAIN] mlockall (run as root for real-time use)");

    if (ecat_system_init(CYCLE_NS) != 0) {{
        fprintf(stderr, "[MAIN] EtherCAT init failed\\n");
        ecat_system_release();
        return EXIT_FAILURE;
    }}

    /* Real-time thread: SCHED_FIFO, optionally pinned to one CPU.
     * Small stacks: with mlockall(MCL_FUTURE) every thread stack is locked in RAM,
     * and the default 8 MB would exceed RLIMIT_MEMLOCK for normal users. */
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, THREAD_STACK_SIZE);
    pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
    pthread_attr_setschedparam(&attr, &sp);
#if CPU_AFFINITY >= 0
    {{
        cpu_set_t cpus;
        CPU_ZERO(&cpus);
        CPU_SET(CPU_AFFINITY, &cpus);
        pthread_attr_setaffinity_np(&attr, sizeof(cpus), &cpus);
    }}
#endif
    int err = pthread_create(&rt_task, &attr, ecat_thread, NULL);
    pthread_attr_destroy(&attr);
    pthread_attr_init(&attr);                      /* plain attributes, same small stack */
    pthread_attr_setstacksize(&attr, THREAD_STACK_SIZE);
    if (err) {{
        fprintf(stderr, "[MAIN] cannot start the SCHED_FIFO thread (%s): running WITHOUT real-time "
                        "priority, start with sudo for real use\\n", strerror(err));
        err = pthread_create(&rt_task, &attr, ecat_thread, NULL);
    }}
    if (!err)
        err = pthread_create(&out_task, &attr, print_thread, NULL);
    pthread_attr_destroy(&attr);
    if (err) {{
        fprintf(stderr, "[MAIN] pthread_create: %s\\n", strerror(err));
        run = 0;
        ecat_system_release();
        return EXIT_FAILURE;
    }}

    if (seconds > 0) {{
        for (int s = 0; s < seconds && run; ++s)
            sleep(1);
        run = 0;
    }}
    pthread_join(rt_task, NULL);
    pthread_join(out_task, NULL);

    printf("\\n[MAIN] stopped: %u cycles with incomplete data, %u disconnect(s)\\n",
           ecat_status()->domain_errors, ecat_status()->outages);
    ecat_system_release();
    return exit_code;
}}
"""


CIA402_H = """\
/* cia402_servo.h - CiA 402 drive state machine helper */
#ifndef CIA402_SERVO_H_
#define CIA402_SERVO_H_

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Statusword bits */
#define SW_READY_TO_SWITCH_ON   0
#define SW_SWITCHED_ON          1
#define SW_OPERATION_ENABLED    2
#define SW_FAULT                3
#define SW_VOLTAGE_ENABLED      4
#define SW_QUICK_STOP           5
#define SW_SWITCH_ON_DISABLED   6
#define SW_TARGET_REACHED       10

/* Controlword commands */
#define CTRL_SHUTDOWN           0x0006
#define CTRL_SWITCH_ON          0x0007
#define CTRL_ENABLE_OPERATION   0x000F
#define CTRL_FAULT_RESET        0x0080

/* Modes of operation (0x6060) */
#define OP_MODE_CSP  8
#define OP_MODE_CSV  9
#define OP_MODE_CST  10

/* Given the drive's statusword, compute the next controlword that moves it
 * towards "operation enabled". Returns 1 once the drive is enabled. */
int ServoOn_GetCtrlWrd(uint16_t statusword, uint16_t *controlword);

#ifdef __cplusplus
}
#endif
#endif /* CIA402_SERVO_H_ */
"""

CIA402_C = """\
/* cia402_servo.c - CiA 402 drive state machine helper */
#include "cia402_servo.h"

#define BIT(sw, b) (((sw) >> (b)) & 1u)

int ServoOn_GetCtrlWrd(uint16_t sw, uint16_t *cw)
{
    if (BIT(sw, SW_FAULT)) {                    /* Fault -> reset */
        *cw = CTRL_FAULT_RESET;
        return 0;
    }
    if (BIT(sw, SW_SWITCH_ON_DISABLED)) {       /* Switch on disabled -> shutdown */
        *cw = CTRL_SHUTDOWN;
        return 0;
    }
    if (BIT(sw, SW_OPERATION_ENABLED)) {        /* Operation enabled: keep it */
        *cw = CTRL_ENABLE_OPERATION;
        return 1;
    }
    if (BIT(sw, SW_SWITCHED_ON)) {              /* Switched on -> enable operation */
        *cw = CTRL_ENABLE_OPERATION;
        return 0;
    }
    if (BIT(sw, SW_READY_TO_SWITCH_ON)) {       /* Ready to switch on -> switch on */
        *cw = CTRL_SWITCH_ON;
        return 0;
    }
    *cw = CTRL_SHUTDOWN;
    return 0;
}
"""


def file_names(m: dict) -> list[str]:
    p = m["prj"]
    return ["CMakeLists.txt", "main.h", "main.c", f"{p}.h", f"{p}.c", f"{p}_pdo.h", f"{p}_pdo.c",
            "cia402_servo.h", "cia402_servo.c"]


def generate_all(cfg: dict, j: dict) -> dict[str, str]:
    """Return {file name: content} for the whole project."""
    m = build_model(j, cfg)
    p = m["prj"]
    return {
        "CMakeLists.txt": gen_cmake(m),
        "main.h": gen_main_h(m),
        "main.c": gen_main_c(m),
        f"{p}.h": gen_ecat_h(m),
        f"{p}.c": gen_ecat_c(m),
        f"{p}_pdo.h": gen_pdo_h(m),
        f"{p}_pdo.c": gen_pdo_c(m),
        "cia402_servo.h": CIA402_H,
        "cia402_servo.c": CIA402_C,
    }


def project_dir_name(j: dict) -> str:
    return c_ident(j["ProjectInfo"][0]["Name"], "ecat_project")
