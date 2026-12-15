"""Test fixtures: the synthetic invoice generator lives in app.samples (it is also used at runtime)."""

from app.samples import (  # noqa: F401
    FONT_PATH,
    LABEL_X,
    LAYOUT,
    PAGE_SIZE,
    ROWS,
    VALUE_X,
    make_invoice,
    render_invoice,
)
