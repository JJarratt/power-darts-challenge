"""Available interface themes.

A theme is a slug, a display label and the colours the browser chrome and
PWA manifest should use. The actual palette lives in
``app/static/css/app.css`` as a ``[data-theme="<slug>"]`` token block;
adding a theme means adding one entry here plus one token block there.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    slug: str
    label: str
    description: str
    theme_color: str
    background_color: str
    swatches: tuple[str, ...] = ()
    color_scheme: str = "dark"


DRACULA = Theme(
    slug="dracula",
    label="Purple Dracula",
    description="Classic dark violet with neon vapour accents.",
    theme_color="#282A36",
    background_color="#282A36",
    swatches=("#ff79c6", "#bd93f9", "#8be9fd"),
)

MVGREEN = Theme(
    slug="mvgreen",
    label="Green Machine",
    description="Near-black charcoal with signature greens and acid lime.",
    theme_color="#080A08",
    background_color="#080A08",
    swatches=("#00E640", "#00B83F", "#B7F500"),
)

STEEL = Theme(
    slug="steel",
    label="Blue Steeltip",
    description="Cool blue-grey with navy and steel blue.",
    theme_color="#F4F7FB",
    background_color="#F4F7FB",
    swatches=("#142342", "#1E5A8A", "#3B82F6"),
    color_scheme="light",
)

THEMES: tuple[Theme, ...] = (DRACULA, MVGREEN, STEEL)
THEME_BY_SLUG: dict[str, Theme] = {theme.slug: theme for theme in THEMES}
DEFAULT_THEME = DRACULA.slug


def resolve_theme(slug: str | None) -> Theme:
    """Return the theme for a slug, falling back to the default."""
    return THEME_BY_SLUG.get((slug or "").strip().lower(), DRACULA)
