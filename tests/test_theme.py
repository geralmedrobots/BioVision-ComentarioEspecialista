"""Verifica o contraste da paleta usada em texto e foco do editor."""

import pytest

from views.theme import ACTION_HOVER, DANGER, INK, PRIMARY, SURFACE, TEXT_ON_ACTION


def _relative_luminance(color: str) -> float:
    rgb = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in rgb
    ]
    return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


@pytest.mark.parametrize(
    ("foreground", "background"),
    [(INK, SURFACE)]
    + [
        (TEXT_ON_ACTION, background)
        for background in (PRIMARY, DANGER, INK, *ACTION_HOVER.values())
    ],
)
def test_text_and_action_colors_keep_readable_contrast(foreground, background):
    low, high = sorted(map(_relative_luminance, (foreground, background)))
    assert (high + 0.05) / (low + 0.05) >= 4.5
