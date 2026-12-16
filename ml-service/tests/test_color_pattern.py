import numpy as np
from PIL import Image

from src.color_pattern_embedder import embed_pil, foreground_mask


def test_descriptors_are_l2_normalised():
    img = Image.fromarray((np.random.default_rng(0).random((80, 60, 3)) * 255).astype("uint8"))
    c, p = embed_pil(img)
    assert c.shape == (1808,) and p.shape == (38,)
    assert abs(np.linalg.norm(c) - 1) < 1e-4 and abs(np.linalg.norm(p) - 1) < 1e-4


def test_white_background_is_ignored_for_colour():
    a = np.full((80, 60, 3), 255, np.uint8)
    a[20:60, 15:45] = [200, 30, 30]          # red garment on white
    b = a.copy()
    b[:, :] = 255
    b[10:70, 5:55] = [200, 30, 30]           # bigger red garment, less background
    ca, _ = embed_pil(Image.fromarray(a))
    cb, _ = embed_pil(Image.fromarray(b))
    assert float(ca @ cb) > 0.99             # same colour regardless of background area


def test_all_white_garment_keeps_pixels():
    rgb = np.ones((40, 30, 3))
    assert foreground_mask(rgb).all()
