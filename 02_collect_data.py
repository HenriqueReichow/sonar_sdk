#!/usr/bin/env python3
"""
02_collect_data.py  —  Coleta sincronizada P900 + BlueROV2 (Ubuntu)
====================================================================
Salva por frame:
  imgs/<timestamp>.npy       — matriz float32 shape (W, H) = (beams, range_bins)
  imgs/<timestamp>.png       — versão filtrada visível
  synchronized_summary.csv  — pose + metadados por frame (mesmo formato SEE)

USO:
  python 02_collect_data.py --sonar-ip 192.168.1.45 --mav-uri udp:0.0.0.0:14550
"""

import argparse
import csv
import json
import math
import os
import sys
import threading
import time
from ctypes import c_ushort
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)
sys.path.insert(0, os.path.join(current_dir, "include"))

SONAR_IP_DEFAULT = "192.168.1.45"
MAV_URI_DEFAULT  = "udp:0.0.0.0:14550"
INTENSITY_THRESH = 0.30   


class P900Sonar:
    def __init__(self, ip: str):
        try:
            import include.bvt_python as bvt
        except ImportError:
            raise RuntimeError(
                "Nao foi possivel importar o SDK.\n"
                "Certifique-se de rodar o script dentro da pasta sonar_sdk:\n"
                "  cd /home/lh/Documents/TCC/library/sonar_sdk"
            )
        self._bvt = bvt

        print("[P900] Inicializando SDK...")
        bvt.SDK.init()
        print(f"[P900] SDK v{bvt.SDK.major_version()}.{bvt.SDK.minor_version()} OK")

        self._son = bvt.Sonar()
        print(f"[P900] Conectando em {ip} ...")
        self._son.open("NET".encode("utf-8"), ip.encode("utf-8"))

        if not self._son.is_connected:
            raise RuntimeError(f"Sonar nao conectou em {ip}. Verifique a alimentacao PoE e a rede.")

        self._head = self._son.get_head(0)
        print(f"[P900] Conectado. Modelo: {self._son.sonar_model_name} | Serie: {self._son.serial_number}")

    def get_frame(self):
        ping = self._head.get_ping(-1)  
        ts   = float(ping.timestamp)
        mag  = ping.get_image_r_theta()

        W = mag.width   
        H = mag.height  

        count  = W * H
        buffer = (c_ushort * count)()
        mag.copy_bits(buffer, count)
        arr = np.ctypeslib.as_array(buffer).reshape((H, W)).T.astype(np.float32)

        del mag
        del ping
        return arr, ts

    def close(self):
        try:
            del self._son
        except Exception:
            pass
        try:
            self._bvt.SDK.shutdown()
        except Exception:
            pass
        print("[P900] Sonar fechado.")


class BlueROV2:
    def __init__(self, mav_uri: str):
        from pymavlink import mavutil
        self._pose = {"x": 0.0, "y": 0.0, "z": 0.0, "roll": 0.0, "pitch": 0.0, "yaw": 0.0}
        self._lock    = threading.Lock()
        self._running = True

        print(f"[ROV] Conectando MAVLink em {mav_uri} ...")
        self._mav = mavutil.mavconnection(mav_uri) if hasattr(mavutil, 'mavconnection') else mavutil.mavlink_connection(mav_uri)
        self._mav.wait_heartbeat(timeout=15)
        print(f"[ROV] Heartbeat OK — sys={self._mav.target_system} comp={self._mav.target_component}")

        self._mav.mav.request_data_stream_send(
            self._mav.target_system,
            self._mav.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_ALL,
            10, 1
        )

        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        while self._running:
            try:
                msg = self._mav.recv_match(type=["ATTITUDE", "LOCAL_POSITION_NED"], blocking=True, timeout=1.0)
                if not msg:
                    continue
                with self._lock:
                    if msg.get_type() == "ATTITUDE":
                        self._pose.update({
                            "roll":  round(math.degrees(msg.roll), 3),
                            "pitch": round(math.degrees(msg.pitch), 3),
                            "yaw":   round(math.degrees(msg.yaw) % 360, 3),
                        })
                    elif msg.get_type() == "LOCAL_POSITION_NED":
                        self._pose.update({
                            "x": round(float(msg.x), 4),
                            "y": round(float(msg.y), 4),
                            "z": round(float(msg.z), 4),
                        })
            except Exception:
                pass

    @property
    def pose(self):
        with self._lock:
            return dict(self._pose)

    def close(self):
        self._running = False


def arr_to_png(arr: np.ndarray) -> Image.Image:
    mx = float(arr.max())
    if mx == 0:
        return Image.fromarray(np.zeros(arr.T.shape, dtype=np.uint8), mode="L")
    norm = arr / mx                          
    out  = (norm * 255).astype(np.uint8).T  
    out[out < int(INTENSITY_THRESH * 255)] = 0
    return Image.fromarray(out, mode="L")


def build_live_preview(arr: np.ndarray) -> np.ndarray:
    image = arr_to_png(arr).convert("L")
    return np.array(image, dtype=np.uint8)


def show_live_window(arr: np.ndarray, window_name: str = "Sonar live stream"):
    try:
        preview = build_live_preview(arr)
        cv2.imshow(window_name, preview)
        cv2.waitKey(1)
    except Exception as exc:
        print(f"[live] could not show preview window: {exc}")


def save_frame(arr: np.ndarray, ts: float, imgs_dir: Path):
    dt        = datetime.fromtimestamp(ts)
    fname     = dt.strftime("%Y%m%d_%H%M%S_%f")
    npy_path  = imgs_dir / f"{fname}.npy"
    png_path  = imgs_dir / f"{fname}.png"

    np.save(str(npy_path), arr)
    arr_to_png(arr).save(str(png_path), format="PNG")
    return fname


def collect(sonar, rov, out_dir: Path, target_frames: int, args):
    imgs_dir = out_dir / "imgs"
    imgs_dir.mkdir(parents=True, exist_ok=True)

    window_name = "Sonar live stream"
    window_opened = False
    if getattr(args, "show_live", False):
        try:
            cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(window_name, 800, 600)
            window_opened = True
        except Exception as exc:
            print(f"[live] unable to open preview window: {exc}")

    csv_path = out_dir / "synchronized_summary.csv"
    csv_fields = [
        "image_filename", "timestamp_unix", "x", "y", "z", "roll", "pitch", "yaw",
        "XKF3", "AHR2.Roll", "AHR2.Pitch", "AHR2.Yaw", "sonar_max_val"
    ]

    graus_visitados = set()
    n_frames  = 0
    t_start   = time.time()

    print(f"\n{'='*58}")
    print(f"  COLETANDO — alvo: {target_frames} frames")
    print(f"  Saida: {out_dir}")
    print(f"{'='*58}\n")

    with open(csv_path, "w", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=csv_fields)
        writer.writeheader()

        try:
            while n_frames < target_frames:
                t0 = time.time()

                try:
                    arr, sonar_ts = sonar.get_frame()
                except Exception as e:
                    print(f"\n[!] Sonar erro: {e}")
                    time.sleep(0.2)
                    continue

                pose = rov.pose
                fname = save_frame(arr, sonar_ts, imgs_dir)

                if window_opened:
                    show_live_window(arr, window_name=window_name)

                writer.writerow({
                    "image_filename": f"{fname}.npy",
                    "timestamp_unix": f"{sonar_ts:.6f}",
                    "x":              pose["x"], "y": pose["y"], "z": pose["z"],
                    "roll":           pose["roll"], "pitch": pose["pitch"], "yaw": pose["yaw"],
                    "XKF3":           pose["z"],
                    "AHR2.Roll":      pose["roll"], "AHR2.Pitch": pose["pitch"], "AHR2.Yaw": pose["yaw"],
                    "sonar_max_val":  float(arr.max()),
                })
                csv_file.flush()

                graus_visitados.add(int(pose["yaw"] % 360))
                yaw_coverage = len(graus_visitados)
                n_frames += 1
                elapsed  = time.time() - t_start
                fps      = n_frames / max(elapsed, 0.001)

                print(
                    f"\r  [{elapsed:5.0f}s] "
                    f"Frames:{n_frames:4d}/{target_frames} | "
                    f"FPS:{fps:4.1f} | "
                    f"Yaw:{pose['yaw']:6.1f}° | "
                    f"Cob:{yaw_coverage:3d}°/360° | "
                    f"Z:{pose['z']:+.2f}m | "
                    f"Max:{arr.max():.0f}",
                    end=""
                )

                if yaw_coverage >= 355 and n_frames < target_frames:
                    print(f"\n  [✓] 360° de cobertura atingidos!")

                time.sleep(max(0, 0.1 - (time.time() - t0)))

        except KeyboardInterrupt:
            print(f"\n\n  Parado pelo usuario.")

    if window_opened:
        cv2.destroyAllWindows()

    print(f"\n\n  Frames coletados : {n_frames}")
    print(f"  CSV salvo        : {csv_path}")
    return n_frames


def save_metadata(out_dir: Path, args, n_frames: int):
    meta = {
        "experiment_date":    datetime.now().isoformat(),
        "sonar_ip":           args.sonar_ip,
        "mav_uri":            args.mav_uri,
        "n_frames_collected": n_frames,
        "target_frames":      args.target_frames,
        "scene": {
            "pipe_diameter_m":  args.pipe_diameter, "pipe_height_m":    args.pipe_height,
            "pipe_x_m":         args.pipe_x,        "pipe_y_m":         args.pipe_y,
            "rov_depth_m":      args.rov_depth,     "standoff_m":       args.standoff,
            "pitch_angle_deg":  args.pitch_angle,
        }
    }
    with open(out_dir / "experiment_metadata.json", "w") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"  Metadata salvo   : {out_dir / 'experiment_metadata.json'}")


def parse_args():
    p = argparse.ArgumentParser(description="Coleta sincronizada P900 + BlueROV2 (Ubuntu)", formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--sonar-ip",      default=SONAR_IP_DEFAULT)
    p.add_argument("--mav-uri",       default=MAV_URI_DEFAULT)
    p.add_argument("--output-dir",    default="coleta1")
    p.add_argument("--target-frames", type=int,   default=300)
    p.add_argument("--pipe-diameter", type=float, default=0.05)
    p.add_argument("--pipe-height",   type=float, default=1.0)
    p.add_argument("--pipe-x",        type=float, default=0.0)
    p.add_argument("--pipe-y",        type=float, default=0.0)
    p.add_argument("--rov-depth",     type=float, default=1.5)
    p.add_argument("--standoff",      type=float, default=1.5)
    p.add_argument("--pitch-angle",   type=float, default=-10.0)
    p.add_argument("--sonar-only", action="store_true", help="Testa apenas o sonar, ignorando o ROV")
    p.add_argument("--show-live", action="store_true", help="Mostra uma janela OpenCV com a imagem do sonar durante a coleta")
    return p.parse_args()


def main():
    args = parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sonar = P900Sonar(args.sonar_ip)
    if args.sonar_only:
        print("[INFO] Modo SOCADO NO SONAR ativo. Ignorando conexão com o ROV...")
        class DummyROV:
            @property
            def pose(self):
                return {"x": 0.0, "y": 0.0, "z": 0.0, "roll": 0.0, "pitch": 0.0, "yaw": 0.0}
            def close(self): pass
        rov = DummyROV()
    else:
        rov = BlueROV2(args.mav_uri)

    try:
        n = collect(sonar, rov, out_dir, args.target_frames, args)
    finally:
        sonar.close()
        rov.close()

    save_metadata(out_dir, args, n)
    print("\n  PRONTO!")


if __name__ == "__main__":
    main()