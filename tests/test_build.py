"""Build generated projects against the IgH master library and run them on a fake master.

Needs cmake, a C compiler and an IgH EtherCAT master install (headers + libethercat).
Point ETHERLAB_DIR at its prefix (default /opt/etherlab); scripts/build_igh_userlib.sh
builds the userspace library without the kernel modules. Skipped when not available.
"""
import os
import shutil
import subprocess

import pytest

from conftest import GATEWAY, ROOT, SERVO
from ecat_tools.codegen import generate_all
from ecat_tools.esi import DEFAULT_PROJECT, DEFAULT_SLAVE, build_json, parse_esi, select_all

ETHERLAB = os.environ.get("ETHERLAB_DIR", "/opt/etherlab")
HAVE_IGH = os.path.isfile(os.path.join(ETHERLAB, "include", "ecrt.h"))
pytestmark = pytest.mark.skipif(
    not (HAVE_IGH and shutil.which("cmake") and shutil.which("cc")),
    reason=f"needs cmake, cc and the IgH master in ETHERLAB_DIR={ETHERLAB}")


def generate(tmp_path, esi_path, cfg=None, **slave):
    esi = parse_esi(esi_path)
    j = build_json(dict(DEFAULT_PROJECT, name=esi["device_name"]), dict(DEFAULT_SLAVE, **slave), esi, select_all(esi))
    files = generate_all(dict(cfg or {}), j)
    src = tmp_path / "src"
    src.mkdir()
    for name, text in files.items():
        (src / name).write_text(text)
    prj = next(n[:-len("_pdo.c")] for n in files if n.endswith("_pdo.c"))
    return src, prj


def build(src, prefix):
    bld = src.parent / "build"
    subprocess.run(["cmake", "-S", str(src), "-B", str(bld), f"-DETHERLAB_DIR={prefix}",
                    "-DCMAKE_C_FLAGS=-Werror"], check=True, capture_output=True, text=True)
    r = subprocess.run(["cmake", "--build", str(bld)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "warning" not in r.stdout + r.stderr
    return bld


@pytest.fixture(scope="session")
def fake_prefix(tmp_path_factory):
    """Prefix with the real ecrt.h and the fake libethercat from tests/fake_ecrt."""
    p = tmp_path_factory.mktemp("fake_igh")
    (p / "lib").mkdir()
    os.symlink(os.path.join(ETHERLAB, "include"), p / "include")
    subprocess.run(["cc", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", "-O2",
                    f"-I{ETHERLAB}/include", os.path.join(ROOT, "tests", "fake_ecrt", "fake_ecrt.c"),
                    "-o", str(p / "lib" / "libethercat.so")], check=True)
    return p


@pytest.mark.parametrize("esi, slave", [(GATEWAY, {}), (SERVO, {"dc": True}), (GATEWAY, {"copies": 3})])
def test_builds_against_real_library(tmp_path, esi, slave):
    src, prj = generate(tmp_path, esi, **slave)
    bld = build(src, ETHERLAB)
    assert (bld / prj).is_file()


def run(exe, *args, env=None, timeout=30):
    e = dict(os.environ, **(env or {}))
    return subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=timeout, env=e)


def test_runs_and_recovers_from_unplug(tmp_path, fake_prefix):
    src, prj = generate(tmp_path, SERVO, {"print_interval_ms": 500}, dc=True)
    exe = build(src, fake_prefix) / prj
    r = run(exe, "-t", "3", env={"FAKE_ECAT_DROP": "800:1500"})
    assert r.returncode == 0, r.stderr
    assert "[ECAT] link DOWN" in r.stderr
    assert "data complete again" in r.stderr
    assert "1 disconnect(s)" in r.stdout
    assert "Limit_switch=" in r.stdout and "Position_actual_value=" in r.stdout


def test_gives_up_after_max_bad_cycles(tmp_path, fake_prefix):
    src, prj = generate(tmp_path, GATEWAY, {"max_reconnect": 300})
    exe = build(src, fake_prefix) / prj
    r = run(exe, "-t", "5", "-q", env={"FAKE_ECAT_DROP": "500:100000"})
    assert r.returncode == 1
    assert "giving up" in r.stderr


def test_several_copies(tmp_path, fake_prefix):
    src, prj = generate(tmp_path, GATEWAY, {"print_interval_ms": 1000}, copies=2, pos=1)
    exe = build(src, fake_prefix) / prj
    r = run(exe, "-t", "2")
    assert r.returncode == 0, r.stderr
    assert "2 slave(s)" in r.stdout
    assert "[1] 0x1A00" in r.stdout


def test_no_master(tmp_path, fake_prefix):
    src, prj = generate(tmp_path, GATEWAY)
    exe = build(src, fake_prefix) / prj
    r = run(exe, env={"FAKE_ECAT_NO_MASTER": "1"})
    assert r.returncode == 1
    assert "cannot request master" in r.stderr
