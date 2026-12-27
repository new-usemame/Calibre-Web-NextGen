# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Canonical validation and defaults for per-user web-reader appearance."""

READER_THEMES = {"lightTheme", "darkTheme", "sepiaTheme", "blackTheme"}
READER_FONTS = {"default", "Yahei", "SimSun", "KaiTi", "Arial", "Literata",
                "Bitter", "EB Garamond", "Atkinson Hyperlegible Next", "OpenDyslexic"}
READER_SPREADS = {"spread", "nonespread"}
READER_LINE_WIDTHS = {"comfortable", "full"}
READER_FLOWS = {"pages", "scroll"}
READER_ALIGNMENTS = {"book", "left", "justify"}

READER_DEFAULTS = {
    "theme": "lightTheme",
    "font": "default",
    "fontSize": 100,
    "margin": 16,
    "lineHeight": 150,
    # Two pages need a wide window; a narrower one shows one page whatever this says.
    "spread": "spread",
    "lineWidth": "comfortable",
    "flow": "pages",
    "align": "book",
    "reflow": True,
}


def reader_setting_int(value, lo, hi):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return max(lo, min(hi, int(value)))
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return max(lo, min(hi, int(value.strip())))
    return None


def sanitize_reader_settings(payload, custom_font_ids=None):
    """Return only known, typed reader settings from an arbitrary mapping."""
    if not isinstance(payload, dict):
        return {}
    out = {}
    if payload.get("theme") in READER_THEMES:
        out["theme"] = payload["theme"]
    valid_fonts = READER_FONTS | set(custom_font_ids or ())
    font = payload.get("font")
    if isinstance(font, str) and font in valid_fonts:
        out["font"] = font
    if payload.get("spread") in READER_SPREADS:
        out["spread"] = payload["spread"]
    if payload.get("lineWidth") in READER_LINE_WIDTHS:
        out["lineWidth"] = payload["lineWidth"]
    if payload.get("flow") in READER_FLOWS:
        out["flow"] = payload["flow"]
    if payload.get("align") in READER_ALIGNMENTS:
        out["align"] = payload["align"]
    for key, lo, hi in (
        ("fontSize", 75, 200),
        ("margin", 0, 80),
        ("lineHeight", 100, 220),
    ):
        value = reader_setting_int(payload.get(key), lo, hi)
        if value is not None:
            out[key] = value
    reflow = payload.get("reflow")
    if isinstance(reflow, bool):
        out["reflow"] = reflow
    elif isinstance(reflow, str) and reflow.strip().lower() in {"true", "false"}:
        out["reflow"] = reflow.strip().lower() == "true"
    return out


def merged_reader_settings(current, patch, custom_font_ids=None):
    """Merge a partial client patch without erasing unrelated saved controls."""
    merged = sanitize_reader_settings(current, custom_font_ids)
    merged.update(sanitize_reader_settings(patch, custom_font_ids))
    return merged


def resolved_reader_settings(current, custom_font_ids=None):
    """Return the complete client contract, applying defaults to missing keys."""
    resolved = dict(READER_DEFAULTS)
    resolved.update(sanitize_reader_settings(current, custom_font_ids))
    return resolved
