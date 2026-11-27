# EtherCAT PDO Mapping Tools

Two small tools to go from a slave's ESI file to a running
[IgH EtherCAT Master](https://gitlab.com/etherlab.org/ethercat) test program in a few minutes:

```
ESI (.xml)  ──►  esi_pdo_mapper.py  ──►  mapping.json  ──►  ecat_codegen.py  ──►  C project (CMake)
                 pick PDO entries                             RT settings
```

Both run as a Tk GUI, or from the command line for scripts and CI.

| `esi_pdo_mapper.py` | `ecat_codegen.py` |
|---|---|
| ![ESI PDO mapper](docs/esi_pdo_mapper.png) | ![Code generator](docs/ecat_codegen.png) |

## Features

**ESI → JSON**
- Reads ESI files with or without XML namespace, `#x` / `0x` / decimal numbers, several `<Device>` elements, localised names.
- Shows every RxPDO/TxPDO with its sync manager, `Fixed` and `Exclude` flags; pick whole PDOs or single entries.
- Refuses selections the slave would reject: a partial fixed PDO, or two PDOs that exclude each other.
- Keeps padding entries, so the PDO layout written to the slave stays correct.

**JSON → C project**
- `CMakeLists.txt` that finds `ecrt.h` / `libethercat` under a configurable prefix.
- PDO tables with all PDOs of one sync manager grouped in one `ec_sync_info_t`.
- A typed process image per slave: `f0_ecat_dev[i].mI_1a00.Statusword` (inputs), `f0_ecat_dev[i].mO_1600.Controlword` (outputs).
- Any ESI name becomes a valid C identifier (`Target position` → `Target_position`, duplicates get `_2`).
- 1-bit entries via `EC_READ_BIT`/`EC_WRITE_BIT`, 8/16/32/64-bit integers, `REAL`, `LREAL`.
- Several identical slaves (`copies`) at consecutive positions.
- Distributed clocks: SYNC0 with `AssignActivate` from the ESI, reference clock selection, application time and clock sync every cycle.
- Real-time loop: `SCHED_FIFO` thread with `clock_nanosleep(CLOCK_MONOTONIC)`, optional CPU pinning, `mlockall`, cycle/jitter statistics, separate print thread. Falls back to normal scheduling with a warning when not run as root.
- Cable unplug / slave power loss: the program logs link and working-counter changes, keeps cycling and continues when the slave is back in OP (the master reconfigures it). Optionally exits after N cycles without valid data.
- SDO helpers, CiA 402 state machine helper, C++-compatible headers.

## Requirements

- Python 3.10+ (standard library only). The GUIs need Tkinter: `sudo apt install python3-tk`.
- To build the generated project: CMake ≥ 3.10, a C compiler, and the IgH EtherCAT master
  (`ecrt.h` + `libethercat`). On a development PC without the kernel modules,
  `scripts/build_igh_userlib.sh` builds just the userspace library into `/opt/etherlab`.
- To run it: the IgH master running on the target (`sudo systemctl start ethercat`).

## Quick start

### GUI

```bash
python3 esi_pdo_mapper.py      # load ESI, tick entries, "Generate JSON", "Save JSON"
python3 ecat_codegen.py        # load JSON, set cycle time / priority, "Generate Project"
```

### Command line

```bash
# Inspect an ESI file
python3 esi_pdo_mapper.py examples/esi/servo_cia402.xml --list

# Map it (all PDOs, or only some with --pdo), with distributed clocks
python3 esi_pdo_mapper.py examples/esi/servo_cia402.xml -o servo.json --dc
python3 esi_pdo_mapper.py examples/esi/servo_cia402.xml -o axis1.json --pdo 0x1600 --pdo 0x1A00

# Generate the project into ./out/<name>/
python3 ecat_codegen.py servo.json -o out --cycle-us 1000 --rt-prio 80 --cpu 3

# Build and run on the target
cmake -S out/Servo_Drive_2_axis_CoE -B build -DETHERLAB_DIR=/opt/etherlab
cmake --build build
sudo ./build/Servo_Drive_2_axis_CoE          # -t 10: stop after 10 s, -q: no printing
```

`--help` on either script lists every option (`--copies`, `--pos`, `--device`, `--max-bad-cycles`, ...).

## The generated project

| File | Content |
|---|---|
| `CMakeLists.txt` | Build, `-DETHERLAB_DIR=` selects the master install |
| `main.c` | Threads, timing, `user_compute()` — put your application code here |
| `main.h` | Process image structs, settings (`CYCLE_NS`, `MAX_RECONNECT`, ...) |
| `<name>.c/.h` | Master/domain setup, cyclic exchange, link monitoring, SDO helpers |
| `<name>_pdo.c/.h` | `ec_pdo_entry_info_t` / `ec_pdo_info_t` / `ec_sync_info_t` tables |
| `cia402_servo.c/.h` | CiA 402 helper: statusword → next controlword |

Application code goes into `user_compute()`, called once per cycle after the inputs were read:

```c
static void user_compute(void)
{
    if (!sys_ready)                 /* first WAKEUP_TIME_S seconds */
        return;
    uint16_t cw;
    ServoOn_GetCtrlWrd(f0_ecat_dev[0].mI_1a00.Statusword, &cw);
    f0_ecat_dev[0].mO_1600.Controlword = cw;
    f0_ecat_dev[0].mO_1600.Target_position = f0_ecat_dev[0].mI_1a00.Position_actual_value;
}
```

Typical console output, here with the cable pulled for about 0.7 s:

```
[ECAT] link DOWN (cable unplugged or device off)
[ECAT] domain working counter 0 (zero)
[ECAT] link UP
[ECAT] AL states: 0x08
[ECAT] domain working counter 3 (complete)
[ECAT] data complete again after 801 bad cycles

t=2.0 s  cycle 1003 us (worst 0)  exec 0 us (worst 0)  link up  slaves 1  WC ok  bad cycles 0
  [0] 0x1A00 Inputs axis 1: Statusword=0x07D9 Position_actual_value=2010 ...
```

## JSON format

The mapping JSON is plain and can be edited by hand
(examples: [`examples/json/`](examples/json/)):

```jsonc
{
  "ProjectInfo": [
    {"PrjDir": ".", "Name": "CanGateway", "Realtime": "preempt-rt", "Language": "c"},
    {"MasterIndex": 0, "SlaveNum": 1, "DomainNum": 1},
    {"DC": false, "DCRefClock": 0, "UseMasterTime": false}
  ],
  "SlaveInfo": [{"Family": 0, "alias": 0, "pos": 0, "copies": 1,
                 "vid": "0x00000ABC", "proCode": "0x00001001", "name": "CanGateway"}],
  "PDOMap": [{
    "Family": 0, "Profile": 0,
    "RxPDO": [{"index": "0x1600", "name": "CAN TX", "sm": 2, "entries": [
      {"index": "0x7000", "subIndex": "1", "dType": "UDINT", "name": "TxCanId", "bitLength": 32, "tableData": {"id": 0}}
    ]}],
    "TxPDO": [ ... ]
  }]
}
```

- Entries with `index` `0x0000` are padding: kept in the PDO table, not in the process image.
- `copies`: number of identical slaves at positions `pos`, `pos+1`, ...; `DCRefClock` is the copy used as reference clock.
- `SlaveInfo[0].dcAssignActivate` (optional) comes from the ESI `<Dc><OpMode>`, default `0x0300`.

JSON files written by the first version of the mapper are still accepted.

## Tests

```bash
pip install -r requirements-dev.txt
sudo bash scripts/build_igh_userlib.sh /opt/etherlab     # once, for the build tests
xvfb-run -a python3 -m pytest -v                     # xvfb-run only needed for the GUI tests
```

- `test_esi.py`, `test_codegen.py`, `test_cli.py`: parsing, selection rules, generated code.
- `test_build.py`: generates projects from the example ESI files and builds them with `-Werror`
  against the real `libethercat`; then builds them against `tests/fake_ecrt/`, a stand-in
  library that simulates slaves (and a cable unplug via `FAKE_ECAT_DROP=<from>:<to>` cycles),
  and runs them: data exchange, recovery after unplug, giving up after `MAX_RECONNECT`,
  several slave copies, no master available.
- `test_gui.py`: both GUIs end to end (needs an X display).

The same runs in GitHub Actions on every push (`.github/workflows/ci.yml`).

## Limitations

- One slave type per project (several copies of it are fine). For a mixed bus, generate one
  project per slave type and merge the tables, or extend the generator.
- One process-data domain.
- Bit fields wider than 1 bit and narrower than a byte (`BIT2`…`BIT7`) are not supported;
  map them as padding or as the containing byte.
- CoE PDO assignment/mapping is written to the slave as selected; slaves with fixed mapping
  must be given exactly their fixed PDOs (the mapper enforces this).
- Tested against IgH master 1.5 (`ecrt.h` 1.5.10) and a simulated bus. Check on real
  hardware before relying on it in a machine.

## License

MIT, see [LICENSE](LICENSE). The IgH EtherCAT master is a separate project
(GPLv2 for the master, LGPLv2.1 for `libethercat`).
