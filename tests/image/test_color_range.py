"""Theme colors must stay valid CSS hex even when a channel is outside 0-255."""

import pathlib

from PIL import Image

from zimscraperlib.image.probing import format_rgb, get_colors, is_hex_color


def test_format_rgb_clamps_channels_outside_a_byte():
    assert format_rgb(256, 4, -1) == "#FF0400"
    assert format_rgb(4, 101, 155) == "#04659B"
    assert is_hex_color(format_rgb(256, 256, 256))


def test_theme_colors_from_a_pure_red_image_are_hex(tmp_path: pathlib.Path):
    path = tmp_path / "red.png"
    Image.new("RGB", (32, 32), (255, 0, 0)).save(path)

    for use_palette in (False, True):
        main, secondary = get_colors(path, use_palette=use_palette)
        assert is_hex_color(main), main
        assert is_hex_color(secondary), secondary
        assert len(main) == 7
        assert len(secondary) == 7
