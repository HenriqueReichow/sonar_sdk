#!/usr/bin/env python3
import argparse
import os
import sys
import threading
import time
import csv
import cv2
from ctypes import c_ushort
from dataclasses import dataclass
from datetime import datetime
import numpy as np
from pymavlink import mavutil

current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(current_dir, "include"))
import include.bvt_python as bvt

OUTPUT_FOLDER = os.path.join(current_dir, "sync_mavlink")
PING_FOLDER = os.path.join(OUTPUT_FOLDER, "pings")

@dataclass
class ROVPose:
    timestamp: float
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0

class MAVLinkPoseSource:
    def __init__(self, mav_uri: str, rate_hz: int = 10):
        self.mav_uri = mav_uri
        self.rate_hz = rate_hz
        self.master = None
        self.latest_pose: ROVPose | None = None
        self._running = False
        self._thread = None
        self._lock = threading.Lock()

    def start(self):
        print(f"Conectando ao MAVLink em {self.mav_uri}...")
        self.master = mavutil.mavlink_connection(self.mav_uri)
        self.master.wait_heartbeat(timeout=30)
        print("Heartbeat recebido com sucesso!")
        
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
                msg = self.master.recv_match(type=["LOCAL_POSITION_NED", "ATTITUDE"], blocking=True, timeout=1.0)
                if msg is None:
                    continue
                self._update_pose_from_msg(msg)
            except Exception as error:
                print(f"Erro na leitura MAVLink: {error}")

    def _update_pose_from_msg(self, msg):
        import math
        with self._lock:
            if self.latest_pose is None:
                self.latest_pose = ROVPose(timestamp=time.time())

            if msg.get_type() == "LOCAL_POSITION_NED":
                self.latest_pose.x = float(msg.x)
                self.latest_pose.y = float(msg.y)
                self.latest_pose.z = float(msg.z)
            elif msg.get_type() == "ATTITUDE":
                self.latest_pose.roll = round(math.degrees(msg.roll), 2)
                self.latest_pose.pitch = round(math.degrees(msg.pitch), 2)
                self.latest_pose.yaw = round(math.degrees(msg.yaw) % 360, 2)
            
            self.latest_pose.timestamp = time.time()

    def get_latest_pose(self) -> ROVPose:
        with self._lock:
            if self.latest_pose is None:
                return ROVPose(timestamp=time.time())
            return ROVPose(
                timestamp=self.latest_pose.timestamp,
                x=self.latest_pose.x, y=self.latest_pose.y, z=self.latest_pose.z,
                roll=self.latest_pose.roll, pitch=self.latest_pose.pitch, yaw=self.latest_pose.yaw
            )

def decode_magimage_to_array(image):
    height = image.height
    width = image.width
    count = height * width
    buffer = (c_ushort * count)()
    image.copy_bits(buffer, count)
    arr = np.ctypeslib.as_array(buffer)
    return arr.reshape((height, width))

def capture_synchronized_data(host: str, mav_uri: str, timeout: float):
    os.makedirs(PING_FOLDER, exist_ok=True)
    
    pose_source = MAVLinkPoseSource(mav_uri=mav_uri)
    pose_source.start()

    bvt.SDK.init()
    csv_path = os.path.join(OUTPUT_FOLDER, "synchronized_summary.csv")

    try:
        sonar = bvt.Sonar()
        sonar.open(b"NET", host.encode("utf-8"))

        if not sonar.is_connected:
            raise RuntimeError("Falha ao conectar no Sonar P900.")

        head = sonar.get_head(0)
        print("Conectado ao Sonar e ao ROV. Iniciando gravacao...")

        with open(csv_path, "w", newline="", encoding="utf-8") as csv_file:
            colunas = ["image_filename", "image_datetime", "time_difference_ms", "X", "Y", "Z", "Roll", "Pitch", "Yaw"]
            writer = csv.DictWriter(csv_file, fieldnames=colunas)
            writer.writeheader()

            frame_idx = 0
            while True:
                try:
                    ping = head.get_ping(-1)
                except bvt.SDKError:
                    time.sleep(timeout)
                    continue

                ping_ts = time.time()
                pose = pose_source.get_latest_pose()

                image = None
                for getter in (ping.get_image, ping.get_image_xy, ping.get_image_r_theta):
                    try:
                        image = getter()
                        break
                    except bvt.SDKError:
                        image = None

                if image is not None:
                    dt = datetime.fromtimestamp(ping_ts)
                    timestamp_str = dt.strftime("%Y%m%d_%H%M%S_") + f"{dt.microsecond:06d}"
                    
                    npy_name = f"sonar_{timestamp_str}.npy"
                    png_name = f"sonar_{timestamp_str}.png"

                    # 1. Salva a Matriz Bruta .npy
                    arr = decode_magimage_to_array(image)
                    np.save(os.path.join(PING_FOLDER, npy_name), arr)

                    # 2. Normaliza e Salva o PNG usando OpenCV (Sem Matplotlib!)
                    arr_min, arr_max = float(arr.min()), float(arr.max())
                    if arr_max > arr_min:
                        arr_norm = ((arr - arr_min) / (arr_max - arr_min) * 255.0).astype(np.uint8)
                    else:
                        arr_norm = np.zeros_like(arr, dtype=np.uint8)
                    cv2.imwrite(os.path.join(PING_FOLDER, png_name), arr_norm)

                    # 3. Escreve a linha correspondente no CSV
                    lag_ms = round(abs(ping_ts - pose.timestamp) * 1000, 1)
                    writer.writerow({
                        "image_filename": npy_name,
                        "image_datetime": dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                        "time_difference_ms": lag_ms,
                        "X": pose.x, "Y": pose.y, "Z": pose.z,
                        "Roll": pose.roll, "Pitch": pose.pitch, "Yaw": pose.yaw
                    })
                    csv_file.flush()

                    print(f"Frame {frame_idx:04d} salvo | Lag: {lag_ms}ms | Yaw: {pose.yaw}°")
                    frame_idx += 1

                del ping
                time.sleep(timeout)

    except KeyboardInterrupt:
        print("\nGravacao encerrada pelo usuario.")
    finally:
        pose_source.stop()
        if 'sonar' in locals():
            del sonar
        bvt.SDK.shutdown()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="192.168.1.45")
    parser.add_argument("--mav-uri", default="udp:0.0.0.0:14550")
    parser.add_argument("--timeout", type=float, default=0.1) # 0.1 = ~10 Hz
    args = parser.parse_args()

    capture_synchronized_data(args.host, args.mav_uri, args.timeout)