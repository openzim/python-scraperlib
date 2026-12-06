import io

import pytest
from PIL import Image

from zimscraperlib.image.colorthief import ColorThief

# Expected values were produced with colorthief 0.2.1, which this module vendors.


def as_png(image: Image.Image) -> io.BytesIO:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    buffer.seek(0)
    return buffer


@pytest.fixture
def two_colors() -> Image.Image:
    image = Image.new("RGB", (4, 1))
    for x in range(4):
        image.putpixel((x, 0), (200, 30, 30) if x < 2 else (30, 30, 200))
    return image


def test_single_pixel_is_not_split():
    image = Image.new("RGB", (1, 1), (10, 20, 30))
    assert ColorThief(as_png(image)).get_palette(color_count=2, quality=1) == [
        (12, 20, 28)
    ]
    assert ColorThief(as_png(image)).get_color(quality=1) == (12, 20, 28)


def test_more_colors_asked_than_in_image(two_colors: Image.Image):
    assert ColorThief(as_png(two_colors)).get_palette(color_count=10, quality=1) == [
        (28, 28, 204),
        (204, 28, 28),
        (68, 28, 208),
        (160, 28, 120),
        (208, 28, 28),
        (208, 28, 28),
        (208, 28, 28),
        (208, 28, 28),
        (208, 28, 28),
    ]


@pytest.mark.parametrize(
    "image",
    [
        pytest.param(Image.new("RGB", (3, 3), (255, 255, 255)), id="white"),
        pytest.param(Image.new("RGBA", (3, 3), (10, 20, 30, 0)), id="transparent"),
    ],
)
def test_no_usable_pixels(image: Image.Image):
    # white and mostly transparent pixels are ignored
    with pytest.raises(Exception, match="Empty pixels when quantize"):
        ColorThief(as_png(image)).get_palette(color_count=2, quality=1)


@pytest.mark.parametrize("color_count", [1, 257])
def test_wrong_number_of_colors(two_colors: Image.Image, color_count: int):
    with pytest.raises(Exception, match="Wrong number of max colors when quantize"):
        ColorThief(as_png(two_colors)).get_palette(color_count=color_count, quality=1)
