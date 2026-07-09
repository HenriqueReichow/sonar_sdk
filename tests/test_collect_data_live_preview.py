import importlib.util
from pathlib import Path

import numpy as np


MODULE_PATH = Path(__file__).resolve().parents[1] / "02_collect_data.py"
SPEC = importlib.util.spec_from_file_location("collect_data_module", MODULE_PATH)
COLLECT_DATA = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(COLLECT_DATA)


def test_build_live_preview_uses_uint8():
    arr = np.array([[0.0, 100.0], [200.0, 400.0]], dtype=np.float32)
    preview = COLLECT_DATA.build_live_preview(arr)
    assert preview.dtype == np.uint8
    assert preview.shape == arr.shape
    assert preview[0, 0] == 0
    assert preview[1, 1] == 255
