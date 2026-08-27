#!/usr/bin/env python3
"""Probe a Runze selection valve directly over pyserial.

Bypasses matterlab_valves/matterlab_serial_device entirely so that what you see
is exactly what came off the wire.

    python runze_probe.py /dev/ttyUSB0

Sweeps RS485 address x baudrate sending the "check motor status" command
(function 0x4a) and prints any frame that comes back.
"""
import argparse
import sys
import time

import serial

STX = 0xCC
ETX = 0xDD
BAUDRATES = (9600, 19200, 38400, 57600, 115200)
FRAME_LEN = 8


def build(address: int, func: int, d1: int = 0x00, d2: int = 0x00) -> bytes:
    frame = bytearray([STX, address, func, d1, d2, ETX])
    checksum = sum(frame)
    frame += bytearray([checksum & 0xFF, (checksum >> 8) & 0xFF])
    return bytes(frame)


def probe(port: str, addresses, baudrates, read_delay: float, verbose: bool):
    hits = []
    for baud in baudrates:
        try:
            conn = serial.Serial(port=port, baudrate=baud, timeout=0.15)
        except serial.SerialException as exc:
            print(f"  !! cannot open {port} at {baud}: {exc}", file=sys.stderr)
            continue

        with conn:
            print(f"\n=== {baud} baud ===")
            noise = 0
            for address in addresses:
                cmd = build(address, 0x4A)
                conn.reset_input_buffer()
                conn.reset_output_buffer()
                conn.write(cmd)
                conn.flush()
                time.sleep(read_delay)
                reply = conn.read(FRAME_LEN)

                if not reply:
                    if verbose:
                        print(f"  addr 0x{address:02x}: (silence)")
                    continue

                noise += 1
                echo = reply.startswith(cmd[: len(reply)])
                tag = "ECHO (adapter loopback)" if echo else "REPLY"
                print(f"  addr 0x{address:02x}: {tag}  tx={cmd.hex(' ')}  rx={reply.hex(' ')}")

                if echo:
                    continue

                if reply[0] == STX and len(reply) == FRAME_LEN:
                    body = reply[:6]
                    want = sum(body)
                    got = reply[6] | (reply[7] << 8)
                    ok = "checksum OK" if want == got else f"checksum BAD (want 0x{want & 0xFFFF:04x}, got 0x{got:04x})"
                    print(f"      -> valid Runze frame, status byte 0x{reply[2]:02x}, {ok}")
                    hits.append((baud, address, reply))
                else:
                    print("      -> not a Runze frame; suspect baud mismatch or line noise")

            if noise == 0:
                print("  (no bytes at any address)")
    return hits


def move_test(port: str, address: int, target: int, baud: int, read_delay: float) -> int:
    """Send a bare 'move to port' command and report whether anything replies.

    The point is not the reply -- it is for you to WATCH THE VALVE. If it
    actuates but stays silent, its receiver works and its transmitter is dead.
    """
    cmd = build(address, 0x44, target, 0x00)
    print(f"Sending 'move to port {target}' to address 0x{address:02x} at {baud} baud")
    print(f"  tx={cmd.hex(' ')}")
    print("  >>> WATCH THE VALVE NOW <<<")
    with serial.Serial(port=port, baudrate=baud, timeout=1.0) as conn:
        conn.reset_input_buffer()
        conn.write(cmd)
        conn.flush()
        time.sleep(read_delay)
        reply = conn.read(FRAME_LEN)

    if reply:
        print(f"  rx={reply.hex(' ')}  -- valve replied; it is not mute after all")
        return 0

    print("  rx=(nothing)")
    print("\nIf the valve MOVED: it receives but cannot transmit -> blown RS485")
    print("  driver in the valve. Not fixable from the host; replace the")
    print("  transceiver/board.")
    print("If the valve DID NOT MOVE: it is not receiving either -> check 24 V")
    print("  power, the valve's drop off the trunk, and power-cycle it.")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("port", help="e.g. /dev/ttyUSB0")
    parser.add_argument("--move", type=int, metavar="PORT",
                        help="send a move-to-PORT command and watch for physical motion. "
                             "ACTUATES THE VALVE -- make sure that is fluidically safe.")
    parser.add_argument("--address", type=lambda s: int(s, 0), default=None,
                        help="probe a single address instead of sweeping 0x00-0x7f")
    parser.add_argument("--baudrate", type=int, default=None,
                        help="probe a single baudrate instead of sweeping")
    parser.add_argument("--skip", type=lambda s: [int(x, 0) for x in s.split(",")], default=[],
                        help="comma-separated addresses to leave alone, e.g. the pump's")
    parser.add_argument("--read-delay", type=float, default=0.1)
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="print silent addresses too")
    args = parser.parse_args()

    if args.move is not None:
        if args.address is None:
            parser.error("--move requires --address (the valve's configured address)")
        return move_test(args.port, args.address, args.move,
                         args.baudrate or 9600, max(args.read_delay, 0.5))

    addresses = [args.address] if args.address is not None else range(0x00, 0x80)
    if args.skip:
        addresses = [a for a in addresses if a not in args.skip]
        print(f"Skipping address(es): {', '.join(f'0x{a:02x}' for a in args.skip)}")
    baudrates = [args.baudrate] if args.baudrate else BAUDRATES

    hits = probe(args.port, addresses, baudrates, args.read_delay, args.verbose)

    print("\n" + "=" * 60)
    if hits:
        print("Responding valve(s):")
        for baud, address, reply in hits:
            print(f"  baudrate={baud}  address=0x{address:02x} ({address})  frame={reply.hex(' ')}")
        print("\nConstruct the driver with those values, e.g.:")
        baud, address, _ = hits[0]
        print(f"  RunzeSelectionValve(com_port={args.port!r}, address={address}, "
              f"num_port=..., baudrate={baud})")
        return 0

    print("No valve responded on any address at any baudrate.")
    print("That points below the protocol layer -- check, in order:")
    print("  1. A/B (D+/D-) polarity: swap the two data lines and rerun.")
    print("  2. Valve power (24 V) present and its status LED behaving.")
    print("  3. You are on the right tty: ls -l /dev/serial/by-id/")
    print("  4. 120 ohm termination across A/B at the bus ends.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
