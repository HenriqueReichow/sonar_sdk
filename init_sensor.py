#!/usr/bin/env python3
"""Initialize the BlueView sonar and listen for multicast UDP ping output on port 1149."""

import argparse
import ipaddress
import os
import socket
import sys
import threading
import time
from ctypes import c_ushort

import matplotlib
if "DISPLAY" not in os.environ:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# Make sure the local SDK wrapper package can be imported.
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(current_dir, "include"))
PING_FOLDER = os.path.join(current_dir, "pings")

import include.bvt_python as bvt


def ensure_bytes(value):
    return value.encode("utf-8") if isinstance(value, str) else value


def open_sonar(host):
    sonar = bvt.Sonar()
    sonar.open(ensure_bytes("NET"), ensure_bytes(host))
    return sonar


def get_multicast_address(sonar):
    try:
        if sonar.supports_multicast:
            address = sonar.network_settings.ipv4_multicast_address
            if isinstance(address, bytes):
                return address.decode("utf-8", errors="replace")
            return address
    except bvt.SDKError:
        pass
    return None


def decode_magimage_to_array(image):
    height = image.height
    width = image.width
    count = height * width
    buffer = (c_ushort * count)()
    image.copy_bits(buffer, count)
    arr = np.ctypeslib.as_array(buffer)
    return arr.reshape((height, width))


def ensure_ping_folder():
    if not os.path.isdir(PING_FOLDER):
        os.makedirs(PING_FOLDER, exist_ok=True)


def make_ping_save_path(index=None, ping=None):
    ensure_ping_folder()
    if index is None:
        timestamp_ms = int(ping.timestamp * 1000) if ping is not None else int(time.time() * 1000)
        return os.path.join(PING_FOLDER, f"ping_{timestamp_ms}.png")
    timestamp_ms = int(ping.timestamp * 1000) if ping is not None else int(time.time() * 1000)
    return os.path.join(PING_FOLDER, f"ping_{index:05d}_{timestamp_ms}.png")


def display_ping_image(ping, save_path=None):
    errors = []
    image = None
    for get_image_fn in (ping.get_image, ping.get_image_xy, ping.get_image_r_theta):
        try:
            image = get_image_fn()
            break
        except bvt.SDKError as error:
            errors.append(str(error))
    if image is None:
        raise RuntimeError("Could not retrieve any ping image: " + " | ".join(errors))

    arr = decode_magimage_to_array(image)
    arr_min = float(arr.min())
    arr_max = float(arr.max())
    if arr_max > arr_min:
        arr_norm = ((arr - arr_min) / (arr_max - arr_min) * 255.0).astype(np.uint8)
    else:
        arr_norm = np.zeros_like(arr, dtype=np.uint8)

    if save_path is None:
        save_path = make_ping_save_path(ping=ping)

    plt.figure(figsize=(8, 6))
    plt.imshow(arr_norm, cmap="gray", aspect="auto")
    plt.title("Sonar Ping Image")
    plt.axis("off")
    plt.tight_layout()
    plt.savefig(save_path, bbox_inches="tight", dpi=150)
    plt.close()
    print(f"Saved sonar image to {save_path}")


def print_ping_info(ping):
    print("Ping received:")
    try:
        print(f"  Timestamp: {ping.timestamp}")
        print(f"  Range: {ping.start_range:.3f} - {ping.stop_range:.3f} m")
        print(f"  Sound speed: {ping.sound_speed}")
        print(f"  Has nav data: {ping.has_nav_data}")
        if ping.has_nav_data:
            nav_data = ping.get_nav_data_copy()
            print(f"  NavData empty: {nav_data.is_empty}")
            try:
                print(f"    Latitude: {nav_data.try_get_latitude('n/a')}")
                print(f"    Longitude: {nav_data.try_get_longitude('n/a')}")
            except Exception as error:
                print(f"    Failed to read NavData fields: {error}")
    except Exception as error:
        print(f"  Failed to print ping details: {error}")


def initialize_sonar(sonar, ping_interval):
    if not sonar.is_connected:
        raise RuntimeError("Sonar is not connected after opening the network device")

    print("Sonar connected.")
    serial = sonar.serial_number
    firmware = sonar.firmware_revision
    print(f"Serial: {serial.decode('utf-8', errors='replace')}" if isinstance(serial, bytes) else f"Serial: {serial}")
    print(f"Firmware: {firmware.decode('utf-8', errors='replace')}" if isinstance(firmware, bytes) else f"Firmware: {firmware}")

    print(f"Supports multicast: {sonar.supports_multicast}")
    multicast_address = get_multicast_address(sonar)
    if multicast_address:
        print(f"Sonar multicast group: {multicast_address}")
    else:
        print("Sonar multicast group is not set or unavailable.")

    head = sonar.get_head(0)
    print("Head retrieved.")

    try:
        if sonar.supports_multicast:
            head.ping_interval = ping_interval
            print(f"Configured ping interval: {ping_interval} ms")
        else:
            print("Warning: sonar does not support multicast ping emission.")
    except bvt.SDKError as error:
        print(f"Warning: could not set ping interval: {error}")

    try:
        ping = head.get_ping(-1)
        print("Requested initial ping from sonar.")
        print_ping_info(ping)
        try:
            display_ping_image(ping, save_path=make_ping_save_path(index=0, ping=ping))
        except Exception as image_error:
            print(f"Warning: could not decode/display image: {image_error}")
        del ping
    except bvt.SDKError as error:
        print(f"Warning: could not retrieve initial ping: {error}")

    return sonar, head, multicast_address


def create_multicast_socket(port, multicast_group, interface_ip=None):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)

    sock.bind(("", port))

    group_bin = socket.inet_aton(multicast_group)
    interface_bin = socket.inet_aton(interface_ip if interface_ip else "0.0.0.0")
    mreq = group_bin + interface_bin
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
    sock.settimeout(0.5)
    return sock


def listen_udp(port, multicast_group, interface_ip, stop_event):
    try:
        sock = create_multicast_socket(port, multicast_group, interface_ip)
        print(f"Listening for multicast UDP packets on {multicast_group}:{port} (interface {interface_ip or 'default'})")
    except Exception as exc:
        print(f"Warning: multicast join failed: {exc}")
        print(f"Falling back to plain UDP bind on 0.0.0.0:{port}")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind(("0.0.0.0", port))
        sock.settimeout(0.5)
        print(f"Listening for UDP packets on 0.0.0.0:{port}")

    try:
        while not stop_event.is_set():
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue

            try:
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
            except Exception:
                pass

            print(file=sys.stderr)
            print(f"[INFO] Received {len(data)} bytes from {addr}", file=sys.stderr)
    finally:
        sock.close()


def parse_args():
    parser = argparse.ArgumentParser(description="Initialize sonar and listen for multicast UDP pings on port 1149.")
    parser.add_argument("--host", default="192.168.1.45", help="Sonar IP address")
    parser.add_argument("--port", type=int, default=1149, help="UDP port to listen on")
    parser.add_argument("--multicast-group", default="239.255.0.1", help="Multicast group to join")
    parser.add_argument("--interface", default=None, help="Local interface IP for multicast membership")
    parser.add_argument("--ping-interval", type=int, default=1000, help="Ping emission interval in ms")
    return parser.parse_args()


def main():
    args = parse_args()
    stop_event = threading.Event()
    udp_thread = None

    try:
        bvt.SDK.init()
        print("BVT SDK initialized.")

        sonar = open_sonar(args.host)
        sonar, head, multicast_address = initialize_sonar(sonar, args.ping_interval)

        if sonar.supports_multicast and multicast_address:
            udp_thread = threading.Thread(target=listen_udp, args=(args.port, args.multicast_group, args.interface, stop_event), daemon=True)
            udp_thread.start()
            print("Press Ctrl+C to stop.")
        else:
            print("Multicast not available; polling live pings directly.")
            print("Press Ctrl+C to stop.")

        ping_index = 1
        while True:
            if not sonar.supports_multicast:
                try:
                    ping = head.get_ping(-1)
                    print_ping_info(ping)
                    try:
                        display_ping_image(ping, save_path=make_ping_save_path(index=ping_index, ping=ping))
                        ping_index += 1
                    except Exception as image_error:
                        print(f"Warning: could not decode/display image: {image_error}")
                    del ping
                except bvt.SDKError as error:
                    print(f"Warning: could not retrieve live ping: {error}")
                time.sleep(1)
            else:
                time.sleep(1)

    except KeyboardInterrupt:
        print("\nStopping...")
    except bvt.SDKError as error:
        print(f"SDK error: {error}")
    except Exception as error:
        print(f"Error: {error}")
    finally:
        stop_event.set()
        if udp_thread is not None:
            udp_thread.join(timeout=1.0)
        try:
            if 'sonar' in locals():
                del sonar
        except Exception:
            pass
        try:
            bvt.SDK.shutdown()
            print("BVT SDK shutdown.")
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
