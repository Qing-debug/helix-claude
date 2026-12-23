"""Pairs the board with Windows again and prints the PnP ID it reports. Sends no key; needs no elevation.

Run it only as firmware/README.md says ("Pairing"; step 6 of "Flash session"): it makes Windows forget the board first,
so until it ends well the PC has no Bluetooth keyboard "Guiness". Afterwards reset the board. No test runs it.

    "$PY" firmware/pair_board.py
"""
import asyncio

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakDeviceNotFoundError

ADDR = "10:20:BA:4E:27:71"
PNP = "00002a50-0000-1000-8000-00805f9b34fb"


async def main() -> None:
    try:
        await BleakClient(ADDR).unpair()  # Windows forgets the board and disconnects it
    except BleakDeviceNotFoundError:
        print("Windows does not know the board: nothing to unpair")  # a second run after a failed pairing
    await asyncio.sleep(3)
    device = await BleakScanner.find_device_by_address(ADDR, timeout=20)
    if device is None:
        raise SystemExit("board not found after unpairing; reset the board and run this again")
    async with BleakClient(device, pair=True, timeout=30, winrt={"use_cached_services": False}) as client:
        print("connected", client.is_connected, "PnP", (await client.read_gatt_char(PNP)).hex())


if __name__ == "__main__":
    asyncio.run(main())
