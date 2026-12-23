"""The board says who it is (spec DES-B4 2.6), and the papers for flashing and pairing say the same (2.8).

Reads the sketch, firmware/README.md and firmware/pair_board.py as text: nothing is compiled, flashed, paired or run.
What the sketch's lines do is checked in tests/input/test_firmware_executor.py, which runs the sketch on the PC.
"""
import ast
import re
from pathlib import Path

from src.input.protocol import BOARD_PNP, VER

FIRMWARE = Path(__file__).resolve().parents[2] / "firmware"
SKETCH = (FIRMWARE / "Helix_BLE" / "Helix_BLE.ino").read_text(encoding="utf-8")
README = (FIRMWARE / "README.md").read_text(encoding="utf-8")
PNP_VERSION = VER << 8  # the wire version as BCD, 2.0.0 (identity::PNP_VERSION)


def _body(signature: str) -> str:
    """The body of the sketch's function whose head holds `signature`, without comments."""
    start = SKETCH.index("{", SKETCH.index(signature))
    depth = 0
    for i in range(start, len(SKETCH)):
        depth += (SKETCH[i] == "{") - (SKETCH[i] == "}")
        if depth == 0:
            return re.sub(r"//[^\n]*", "", SKETCH[start:i])
    raise AssertionError(f"no end of {signature!r}")


def test_setup_gives_the_library_our_numbers_before_begin():
    setup = _body("\nvoid setup()")
    begin = setup.index("bleKeyboard.begin();")
    for call in ("set_vendor_id(identity::PNP_VENDOR)", "set_product_id(identity::PNP_PRODUCT)",
                 "set_version(identity::PNP_VERSION)"):
        assert 0 <= setup.find(f"bleKeyboard.{call};") < begin, call


def test_on_started_writes_the_whole_pnp_id():
    started = _body("virtual void onStarted(")
    found = re.search(r"getServiceByUUID\(NimBLEUUID\(\(uint16_t\)0x180A\)\).*?"
                      r"getCharacteristic\(NimBLEUUID\(\(uint16_t\)0x2A50\)\).*?"
                      r"identity::pnp_id\((\w+)\);\s*\w+->setValue\(\1, sizeof\(\1\)\);", started, re.S)
    assert found, started
    assert started.index("findHidInputReport(pServer)") < found.start()
    assert 'Serial.println("ERROR PnP ID not found");' in started


def test_the_readme_names_the_identity_and_the_boot_line():
    source, vendor, product = BOARD_PNP
    assert f"VID&{source:02X}{vendor:04X}_PID&{product:04X}_REV&{PNP_VERSION:04X}" in README
    pnp = bytes([source]) + b"".join(n.to_bytes(2, "little") for n in (vendor, product, PNP_VERSION))
    assert pnp.hex() in README
    assert f"Starting NimBLE work! wire={VER}" in README


def test_the_readme_has_the_section_the_link_error_points_to():
    assert "\n## Flash session\n" in README  # link.py: "Flash the board: firmware/README.md, 'Flash session'."


def test_the_readme_lists_no_programs():
    for name in ("Get-Process", "tasklist", "Win32_Process"):  # H56: nothing of ours looks for the game
        assert name not in README, name


def test_the_pairing_script_is_for_the_board_of_the_readme():
    text = (FIRMWARE / "pair_board.py").read_text(encoding="utf-8")
    strings = [n.value for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    address = re.search(r"BLE address is\s+`((?:[0-9A-F]{2}:){5}[0-9A-F]{2})`", README)
    assert address
    assert [s for s in strings if re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", s)] == [address[1]]
    assert "00002a50-0000-1000-8000-00805f9b34fb" in strings  # it prints the PnP ID the board gives
