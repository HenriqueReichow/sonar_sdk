#!/usr/bin/env python3
"""Capture synchronized P900 sonar pings and BlueROV2 Navigator MAVLink pose telemetry."""

import argparse
import json
import os
import sys
import threading
import time
from ctypes import c_ushort
from dataclasses import dataclass

import matplotlib
if "DISPLAY" not in os.environ:
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from pymavlink import mavutil

# Make sure the local SDK wrapper package can be imported.
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(current_dir, "include"))

import include.bvt_python as bvt

OUTPUT_FOLDER = os.path.join(current_dir, "sync_mavlink")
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


class MAVLinkPoseSource:
    def __init__(self, mav_uri: str, rate_hz: int = 10):
        self.mav_uri = mav_uri
        self.rate_hz = rate_hz
        self.master = None
        self.latest_pose: ROVPose | None = None
        self._running = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self):
        print(f"Connecting to MAVLink endpoint {self.mav_uri}")
        self.master = mavutil.mavlink_connection(self.mav_uri)
        self.master.wait_heartbeat(timeout=30)
        print(f"MAVLink heartbeat received: system={self.master.target_system} component={self.master.target_component}")
        self.master.mav.request_data_stream_send(
            self.master.target_system,
            self.master.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_ALL,
            self.rate_hz,
            1,
        )
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if self.master is not None:
            self.master.close()

    def _poll_loop(self):
        while self._running:
            try:
                msg = self.master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE", "GLOBAL_POSITION_INT", "SCALED_PRESSURE"], blocking=True, timeout=1.0)
                if msg is None:
                    continue
                self._update_pose_from_msg(msg)
            except Exception as error:
                print(f"Warning: MAVLink read error: {error}")

    def _update_pose_from_msg(self, msg):
        with self._lock:
            if self.latest_pose is None:
                self.latest_pose = ROVPose(timestamp=time.time(), metadata={})

            pose = self.latest_pose
            ts = self._message_timestamp(msg)
            if ts is not None:
                pose.timestamp = ts

            if msg.get_type() == "LOCAL_POSITION_NED":
                pose.x = float(msg.x)
                pose.y = float(msg.y)
                pose.z = float(msg.z)
            elif msg.get_type() == "ATTITUDE":
                pose.roll = float(msg.roll)
                pose.pitch = float(msg.pitch)
                pose.yaw = float(msg.yaw)
            elif msg.get_type() == "GLOBAL_POSITION_INT":
                pose.metadata = pose.metadata or {}
                pose.metadata.update({
                    "lat": msg.lat / 1e7,
                    "lon": msg.lon / 1e7,
                    "relative_alt": msg.relative_alt / 1000.0,
                })
            elif msg.get_type() == "SCALED_PRESSURE":
                pose.metadata = pose.metadata or {}
                pose.metadata.update({
                    "absolute_pressure": msg.press_abs,
                    "temperature": msg.temperature,
                })
            self.latest_pose = pose

    def get_latest_pose(self) -> ROVPose | None:
        with self._lock:
            return self.latest_pose

    @staticmethod
    def _message_timestamp(msg):
        if hasattr(msg, "time_boot_ms") and msg.time_boot_ms is not None:
            return time.time()  # use wall clock as approximate timestamp
        if hasattr(msg, "time_usec") and msg.time_usec is not None:
            return float(msg.time_usec) / 1e6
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


def capture_synchronized_data(host: str, mav_uri: str, timeout: float):
    ensure_folders()
    pose_source = MAVLinkPoseSource(mav_uri=mav_uri)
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
        print(f"Using MAVLink endpoint {mav_uri}")

        ping_index = 0
        while True:
            try:
                ping = head.get_ping(-1)
            except bvt.SDKError as error:
                print(f"Warning: failed to get ping: {error}")
                time.sleep(timeout)
                continue

            ping_ts = float(getattr(ping, "timestamp", time.time()))
            pose = pose_source.get_latest_pose()
            if pose is None:
                pose = ROVPose(timestamp=ping_ts)

            ping_path = make_save_path("ping", ping_index, ping_ts, "png")
            pose_path = make_save_path("pose", ping_index, ping_ts, "json")

            image = None
            for getter in (ping.get_image, ping.get_image_xy, ping.get_image_r_theta):
                try:
                    image = getter()
                    break
                except bvt.SDKError:
                    image = None

            if image is not None:
                save_sonar_image(image, ping_path)
                print(f"Saved sonar image {ping_path}")
            else:
                ping_path = ""
                print("Warning: no sonar image available for this ping")

            save_pose(pose, pose_path)
            print(f"Saved ROV pose {pose_path}")

            sync_path = os.path.join(OUTPUT_FOLDER, f"sync_{ping_index:05d}_{int(ping_ts*1000)}.json")
            with open(sync_path, "w", encoding="utf-8") as handle:
                json.dump({
                    "ping_index": ping_index,
                    "ping_timestamp": ping_ts,
                    "ping_path": ping_path,
                    "pose_path": pose_path,
                    "pose_available": pose is not None,
                    "pose_timestamp": pose.timestamp,
                    "rov_pose": pose.__dict__,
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
    parser = argparse.ArgumentParser(description="Capture synchronized sonar ping images and BlueROV2 pose telemetry via MAVLink.")
    parser.add_argument("--host", default="192.168.1.45", help="Sonar IP address")
    parser.add_argument("--mav-uri", default="udp:0.0.0.0:14550", help="MAVLink connection URI, e.g. udp:0.0.0.0:14550 or tcp:127.0.0.1:5760")
    parser.add_argument("--timeout", type=float, default=1.0, help="Seconds between consecutive live sonar pings")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    capture_synchronized_data(args.host, args.mav_uri, args.timeout)
