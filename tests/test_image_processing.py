from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest

from epubarchiver.image_processing import (
    PageImageCache,
    SpreadSplit,
    crop_roi,
    deskew,
    detect_spread,
    enhance,
    estimate_skew,
    load_image,
    pdf_sha256,
    render_page,
    rotate,
    save_image,
    split_spread,
)
from epubarchiver.models import BBox, PageHalf


def text_block(width: int = 1200, height: int = 1600, x0: int = 100, lines: int = 25) -> np.ndarray:
    image = np.full((height, width), 255, np.uint8)
    for i in range(lines):
        y = 120 + i * 55
        cv2.putText(image, "Lorem ipsum dolor sit amet consectetur", (x0, y), cv2.FONT_HERSHEY_SIMPLEX, 1.1, 0, 3)
    return image


@pytest.mark.parametrize("skew", [2.0, -3.5, 0.0, 1.2])
def test_estimate_skew_recovers_rotation(skew: float) -> None:
    skewed = rotate(text_block(), skew)
    assert estimate_skew(skewed) == pytest.approx(-skew, abs=0.3)


def test_deskew_blank_page() -> None:
    blank = np.full((500, 400), 255, np.uint8)
    out, angle = deskew(blank)
    assert angle == 0.0 and out.shape == blank.shape


def test_enhance_stretches_low_contrast() -> None:
    dull = np.full((100, 100), 150, np.uint8)
    dull[40:60, 10:90] = 110
    out = enhance(dull)
    assert out.min() == 0 and out.max() == 255
    assert enhance(dull, auto=False, brightness=10)[0, 0] == 160


def test_detect_spread_with_dark_gutter() -> None:
    left = text_block(1000, 1300, 80, 20)
    right = text_block(1000, 1300, 80, 20)
    gutter = np.zeros((1300, 60), np.uint8)
    spread = np.hstack([left, gutter, right])
    split = detect_spread(spread)
    assert split is not None
    assert abs(split.left_end - 1000) <= 8
    assert abs(split.right_start - 1060) <= 8
    l_img, r_img = split_spread(spread, split)
    assert l_img.shape[1] == split.left_end
    assert r_img.shape[1] == spread.shape[1] - split.right_start


def test_detect_spread_with_white_gutter() -> None:
    left = text_block(1000, 1300, 80, 20)
    right = text_block(1000, 1300, 80, 20)
    spread = np.hstack([left[:, :950], np.full((1300, 100), 255, np.uint8), right])
    split = detect_spread(spread)
    assert split is not None
    assert 900 <= split.left_end <= 1100
    assert split.left_end == split.right_start


def test_detect_spread_with_grey_noisy_gutter() -> None:
    rng = np.random.default_rng(0)
    spread = np.full((1300, 1600), 255, np.uint8)
    spread[:, 100:760] = text_block(660, 1300, 10, 20)
    spread[:, 840:1500] = text_block(660, 1300, 10, 20)
    gutter = (rng.random((1300, 80)) < 0.3).astype(np.uint8)
    spread[:, 760:840] = np.where(gutter, 0, 255).astype(np.uint8)
    split = detect_spread(spread)
    assert split is not None
    assert 740 <= split.left_end <= 860
    assert 740 <= split.right_start <= 860


def test_portrait_page_is_not_a_spread() -> None:
    assert detect_spread(text_block()) is None


def test_spread_half_offset() -> None:
    split = SpreadSplit(990, 1050)
    assert split.half_offset(PageHalf.LEFT) == 0
    assert split.half_offset(PageHalf.RIGHT) == 1050


def test_crop_roi_clips_and_rejects_outside() -> None:
    image = np.zeros((100, 200), np.uint8)
    crop, box = crop_roi(image, BBox(-10, 10, 150, 500))
    assert box == BBox(0, 10, 150, 100) and crop.shape == (90, 150)
    full, full_box = crop_roi(image, None)
    assert full is image and full_box == BBox(0, 0, 200, 100)
    with pytest.raises(ValueError):
        crop_roi(image, BBox(300, 0, 400, 50))


def test_unicode_path_image_io_and_cache(tmp_path: Path) -> None:
    folder = tmp_path / "Şükrü" / "Masaüstü"
    image = text_block(300, 200, 10, 2)
    target = folder / "görüntü ı.png"
    save_image(target, image)
    assert np.array_equal(load_image(target), image)
    cache = PageImageCache("abc123", root=folder)
    assert cache.get(3, PageHalf.LEFT, 300) is None
    cache.put(3, PageHalf.LEFT, 300, image)
    assert np.array_equal(cache.get(3, PageHalf.LEFT, 300), image)
    cache.path_for(3, PageHalf.LEFT, 300).write_bytes(b"bozuk")
    assert cache.get(3, PageHalf.LEFT, 300) is None


def test_render_and_hash(tmp_path: Path) -> None:
    pdf = tmp_path / "kitap ş.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((50, 100), "Merhaba", fontsize=20)
    doc.save(pdf)
    doc.close()
    with pymupdf.open(pdf) as reopened:
        img = render_page(reopened, 0, dpi=144)
    assert img.shape == (800, 600) and img.dtype == np.uint8
    assert img.min() < 100
    assert len(pdf_sha256(pdf)) == 64


def test_detect_spread_page_printed_on_black() -> None:
    left = np.zeros((1300, 1000), np.uint8)
    left[200:1100:40, 100:900] = 255
    right = text_block(1000, 1300, 80, 20)
    right[:, 150:450] = np.where(np.arange(300) % 3 == 0, 0, right[:, 150:450])
    split = detect_spread(np.hstack([left, right]))
    assert split is not None
    assert abs(split.left_end - 1000) <= 8 and split.left_end == split.right_start
