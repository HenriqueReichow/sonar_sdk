#!/usr/bin/env python3
"""Stream sonar pings to a window and save them to disk in real time."""

from __future__ import annotations

import argparse
import os
import sys
import time
from ctypes import c_ushort
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)
sys.path.insert(0, os.path.join(current_dir, "include"))

try:
    import include.bvt_python as bvt
except ImportError as exc:  # pragma: no cover - import path issue
    raise SystemExit(
        "Could not import the BlueView SDK wrapper. Run this script from the sonar_sdk folder."
    ) from exc


def normalize_frame(frame: np.ndarray) -> np.ndarray:
    """Convert sonar intensities to a display-friendly 8-bit grayscale frame."""
    array = np.asarray(frame)
    if array.ndim == 3:
        array = array[:, :, 0]
    array = np.nan_to_num(array, nan=0.0, posinf=0.0, neginf=0.0)
    array = array.astype(np.float32)
    if array.size == 0:
        return np.zeros((1, 1), dtype=np.uint8)

    min_value = float(array.min())
    max_value = float(array.max())
    if max_value > min_value:
        scaled = (array - min_value) / (max_value - min_value) * 255.0
    else:
        scaled = np.zeros_like(array, dtype=np.float32)
    return scaled.astype(np.uint8)


def make_frame_path(output_dir: Path, index: int, timestamp: float) -> Path:
    frame_dir = output_dir / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    timestamp_ms = int(timestamp * 1000)
    return frame_dir / f"frame_{index:05d}_{timestamp_ms}.png"


def decode_ping_image(image) -> np.ndarray:
    """Decode a BlueView MagImage into a 2D numpy array."""
    height = int(image.height)
    width = int(image.width)
    count = height * width
    buffer = (c_ushort * count)()
    image.copy_bits(buffer, count)
    array = np.ctypeslib.as_array(buffer)
    return array.reshape((height, width))


def get_ping_image(ping):
    """Retrieve an image from a ping using the supported image API."""
    errors = []
    for getter in (ping.get_image, ping.get_image_xy, ping.get_image_r_theta):
        try:
            return decode_ping_image(getter())
        except bvt.SDKError as exc:
            errors.append(str(exc))
    raise RuntimeError("Could not decode any ping image: " + " | ".join(errors))


def stream_sonar(host: str, output_dir: Path, max_frames: int, show_window: bool, record_video: bool, video_fps: int, delay_ms: int) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)

    bvt.SDK.init()
    try:
        sonar = bvt.Sonar()
        sonar.open("NET".encode("utf-8"), host.encode("utf-8"))
        if not sonar.is_connected:
            raise RuntimeError(f"Could not connect to sonar at {host}")

        head = sonar.get_head(0)
        print(f"Connected to sonar {host}. Streaming live frames...")

        window_name = "Sonar live stream"
        video_writer = None
        if record_video:
            video_path = output_dir / "sonar_stream.mp4"
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            video_writer = cv2.VideoWriter(str(video_path), fourcc, video_fps, (640, 480))
            if not video_writer.isOpened():
                raise RuntimeError(f"Could not create video file at {video_path}")
            print(f"Recording video to {video_path}")

        if show_window:
            cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(window_name, 800, 600)

        frame_index = 0
        while True:
            try:
                ping = head.get_ping(-1)
            except Exception as exc:  # pragma: no cover - hardware-dependent path
                print(f"No ping available yet: {exc}")
                time.sleep(0.1)
                continue

            try:
                frame_array = get_ping_image(ping)
            except Exception as exc:
                print(f"Could not read image: {exc}")
                del ping
                continue

            display_frame = normalize_frame(frame_array)
            if display_frame.ndim == 2:
                display_frame_color = cv2.cvtColor(display_frame, cv2.COLOR_GRAY2BGR)
            else:
                display_frame_color = display_frame

            height, width = display_frame_color.shape[:2]
            if record_video and video_writer is not None:
                if width != 640 or height != 480:
                    display_frame_color = cv2.resize(display_frame_color, (640, 480))
                video_writer.write(display_frame_color)

            timestamp = float(getattr(ping, "timestamp", time.time()))
            save_path = make_frame_path(output_dir, frame_index + 1, timestamp)
            cv2.imwrite(str(save_path), display_frame)

            print(f"Frame {frame_index + 1}: saved {save_path}")
            frame_index += 1

            if show_window:
                cv2.imshow(window_name, display_frame_color)
                key = cv2.waitKey(delay_ms) & 0xFF
                if key in (ord("q"), ord("Q"), 27):
                    break

            if max_frames and frame_index >= max_frames:
                break

            del ping

        if show_window:
            cv2.destroyAllWindows()
        if video_writer is not None:
            video_writer.release()
        return frame_index
    finally:
        try:
            bvt.SDK.shutdown()
        except Exception:  # pragma: no cover - shutdown is best effort
            pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stream a sonar ping live and save frames to disk")
    parser.add_argument("--host", default="192.168.1.45", help="Sonar IP address")
    parser.add_argument("--output-dir", default="sonar_live_stream", help="Folder to save PNG frames and MP4 video")
    parser.add_argument("--max-frames", type=int, default=0, help="Stop after this many frames (0 = run until stopped)")
    parser.add_argument("--no-window", action="store_true", help="Disable the OpenCV window and only save files")
    parser.add_argument("--record-video", action="store_true", help="Save a video file alongside the PNG frames")
    parser.add_argument("--video-fps", type=int, default=10, help="FPS used for the saved MP4 video")
    parser.add_argument("--delay-ms", type=int, default=1, help="OpenCV waitKey delay in milliseconds")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        return stream_sonar(
            host=args.host,
            output_dir=Path(args.output_dir),
            max_frames=args.max_frames,
            show_window=not args.no_window,
            record_video=args.record_video,
            video_fps=args.video_fps,
            delay_ms=args.delay_ms,
        )
    except KeyboardInterrupt:
        print("Streaming stopped by user.")
        return 0
    except Exception as exc:
        print(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
