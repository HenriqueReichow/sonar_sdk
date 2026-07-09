import numpy as np

from live_sonar_stream import make_frame_path, normalize_frame


def test_normalize_frame_scales_to_uint8():
    frame = np.array([[0.0, 100.0], [200.0, 400.0]], dtype=np.float32)
    normalized = normalize_frame(frame)
    assert normalized.dtype == np.uint8
    assert normalized.shape == frame.shape
    assert normalized[0, 0] == 0
    assert normalized[1, 1] == 255


def test_make_frame_path_uses_timestamped_filename(tmp_path):
    output_dir = tmp_path / "saved"
    path = make_frame_path(output_dir, 7, 1234.5)
    assert path.parent == output_dir / "frames"
    assert path.name.startswith("frame_00007_")
    assert path.suffix == ".png"
