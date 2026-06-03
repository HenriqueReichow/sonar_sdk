#!/usr/bin/env python3
"""Capture synchronized P900 sonar pings and ROV pose telemetry on Ubuntu/Linux."""

import argparse
import json
import os
import socket
import sys
import threading
import time
from collections import deque
from ctypes import c_ushort
from dataclasses import dataclass

import matplotlib
if "DISPLAY" not in os.environ:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# Make sure the local SDK wrapper package can be imported.
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(current_dir, "include"))

import include.bvt_python as bvt

OUTPUT_FOLDER = os.path.join(current_dir, "sync")
PING_FOLDER = os.path.join(OUTPUT_FOLDER, "pings")
POSE_FOLDER = os.path.join(OUTPUT_FOLDER, "poses")


@dataclass
class ROVPose:
    timestamp: float
    x: float | None = None
    y: float | None = None
    z: float | None = None
    roll: float | None = None
    pitch: float | None = None
    yaw: float | None = None
    metadata: dict | None = None


class ROVPoseSource:
    """Generic ROV pose source using UDP JSON telemetry."""

    def __init__(self, port: int = 5555, buffer_size: int = 65535):
        self.port = port
        self.buffer_size = buffer_size
        self.latest_pose: ROVPose | None = None
        self._running = False
        self._thread: threading.Thread | None = None
        self._socket = None
        self._lock = threading.Lock()

    def start(self):
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("", self.port))
        self._socket.settimeout(1.0)
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        print(f"ROV pose source listening on UDP port {self.port}")

    def stop(self):
        self._running = False
        if self._socket is not None:
            self._socket.close()
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def _poll_loop(self):
        while self._running:
            try:
                data, _ = self._socket.recvfrom(self.buffer_size)
                self._process_message(data)
            except socket.timeout:
                continue
            except Exception as error:
                print(f"Warning: ROV pose source error: {error}")
                continue

    def _process_message(self, data: bytes):
        try:
            payload = json.loads(data.decode("utf-8"))
        except Exception as error:
            print(f"Warning: could not decode ROV pose message: {error}")
            return

        timestamp = payload.get("timestamp", time.time())
        pose = ROVPose(
            timestamp=float(timestamp),
            x=self._as_float(payload.get("x")),
            y=self._as_float(payload.get("y")),
            z=self._as_float(payload.get("z")),
            roll=self._as_float(payload.get("roll")),
            pitch=self._as_float(payload.get("pitch")),
            yaw=self._as_float(payload.get("yaw")),
            metadata={k: v for k, v in payload.items() if k not in {"timestamp", "x", "y", "z", "roll", "pitch", "yaw"}},
        )
        with self._lock:
            self.latest_pose = pose

    def get_latest_pose(self) -> ROVPose | None:
        with self._lock:
            return self.latest_pose

    @staticmethod
    def _as_float(value):
        try:
            return None if value is None else float(value)
        except Exception:
            return None


def ensure_folders():
    os.makedirs(PING_FOLDER, exist_ok=True)
    os.makedirs(POSE_FOLDER, exist_ok=True)


def make_save_path(prefix: str, idx: int, timestamp: float, extension: str) -> str:
    timestamp_ms = int(timestamp * 1000)
    filename = f"{prefix}_{idx:05d}_{timestamp_ms}.{extension}"
    if prefix == "ping":
        return os.path.join(PING_FOLDER, filename)
    return os.path.join(POSE_FOLDER, filename)


def decode_magimage_to_array(image):
    height = image.height
    width = image.width
    count = height * width
    buffer = (c_ushort * count)()
    image.copy_bits(buffer, count)
    arr = np.ctypeslib.as_array(buffer)
    return arr.reshape((height, width))


def save_sonar_image(image, path):
    arr = decode_magimage_to_array(image)
    arr_min = float(arr.min())
    arr_max = float(arr.max())
    if arr_max > arr_min:
        arr_norm = ((arr - arr_min) / (arr_max - arr_min) * 255.0).astype(np.uint8)
    else:
        arr_norm = np.zeros_like(arr, dtype=np.uint8)

    plt.figure(figsize=(8, 6))
    plt.imshow(arr_norm, cmap="gray", aspect="auto")
    plt.axis("off")
    plt.tight_layout()
    plt.savefig(path, bbox_inches="tight", dpi=150)
    plt.close()


def save_pose(pose: ROVPose, path: str):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({
            "timestamp": pose.timestamp,
            "x": pose.x,
            "y": pose.y,
            "z": pose.z,
            "roll": pose.roll,
            "pitch": pose.pitch,
            "yaw": pose.yaw,
            "metadata": pose.metadata,
        }, handle, indent=2)


def capture_synchronized_data(host: str, ping_interval: int, pose_port: int, timeout: float):
    ensure_folders()
    pose_source = ROVPoseSource(port=pose_port)
    pose_source.start()

    bvt.SDK.init()
    try:
        sonar = bvt.Sonar()
        sonar.open(ensure_bytes("NET"), ensure_bytes(host))

        if not sonar.is_connected:
            raise RuntimeError("Sonar is not connected after opening the network device")

        head = sonar.get_head(0)
        print(f"Sonar connected. Serial={sonar.serial_number} Firmware={sonar.firmware_revision}")
        print(f"Supports multicast={sonar.supports_multicast}")
        print(f"ROV pose source listening on UDP {pose_port}")

        ping_index = 0
        while True:
            try:
                ping = head.get_ping(-1)
            except bvt.SDKError as error:
                print(f"Warning: failed to get ping: {error}")
                time.sleep(timeout)
                continue

            ping_ts = float(ping.timestamp if hasattr(ping, "timestamp") else time.time())
            pose = pose_source.get_latest_pose()
            recorded_pose = pose if pose is not None else ROVPose(timestamp=ping_ts)

            ping_path = make_save_path("ping", ping_index, ping_ts, "png")
            pose_path = make_save_path("pose", ping_index, ping_ts, "json")
            sync_metadata = {
                "ping_index": ping_index,
                "ping_timestamp": ping_ts,
                "pose_timestamp": recorded_pose.timestamp,
                "pose_available": pose is not None,
            }

            try:
                image = ping.get_image()
            except bvt.SDKError:
                image = None
            if image is None:
                try:
                    image = ping.get_image_xy()
                except bvt.SDKError:
                    image = None
            if image is None:
                try:
                    image = ping.get_image_r_theta()
                except bvt.SDKError:
                    image = None

            if image is not None:
                save_sonar_image(image, ping_path)
                print(f"Saved sonar image {ping_path}")
            else:
                ping_path = ""
                print("Warning: no sonar image available for this ping")

            save_pose(recorded_pose, pose_path)
            print(f"Saved ROV pose {pose_path}")

            sync_path = os.path.join(OUTPUT_FOLDER, f"sync_{ping_index:05d}_{int(ping_ts*1000)}.json")
            with open(sync_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "ping_index": ping_index,
                    "ping_timestamp": ping_ts,
                    "ping_path": ping_path,
                    "pose_path": pose_path,
                    "pose_available": pose is not None,
                    "pose_timestamp": recorded_pose.timestamp,
                    "rov_pose": recorded_pose.__dict__,
                }, handle, indent=2)
            print(f"Saved sync record {sync_path}")

            ping_index += 1
            del ping
            time.sleep(timeout)

    finally:
        pose_source.stop()
        try:
            if 'sonar' in locals():
                del sonar
        except Exception:
            pass
        try:
            bvt.SDK.shutdown()
        except Exception:
            pass


def ensure_bytes(value):
    return value.encode("utf-8") if isinstance(value, str) else value


def parse_args():
    parser = argparse.ArgumentParser(description="Capture synchronized sonar ping images and ROV pose telemetry.")
    parser.add_argument("--host", default="192.168.1.45", help="Sonar IP address")
    parser.add_argument("--pose-port", type=int, default=5555, help="UDP port for incoming ROV pose JSON messages")
    parser.add_argument("--ping-interval", type=int, default=1000, help="Requested ping interval in milliseconds")
    parser.add_argument("--timeout", type=float, default=1.0, help="Seconds between consecutive live sonar pings")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    capture_synchronized_data(args.host, args.ping_interval, args.pose_port, args.timeout)
