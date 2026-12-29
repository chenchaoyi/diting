"""Shared Textual CSS builders for diting modal screens."""

from __future__ import annotations


def scrollable_modal_css(
    cls_name: str,
    prefix: str,
    *,
    width: int = 100,
    border_color: str = "$accent",
) -> str:
    """Standard scrollable modal CSS (`#{prefix}-box`, `-scroll`, `-content`, `-footer`).

    Includes ``max-width: 96%`` so modals degrade cleanly on 80-column terminals
    while preserving their preferred desktop width on wider viewports.
    """
    return f"""
    {cls_name} {{
        align: center middle;
    }}
    {cls_name} > #{prefix}-box {{
        width: {width};
        max-width: 96%;
        height: 90%;
        border: heavy {border_color};
        padding: 1 2;
        background: $surface;
    }}
    {cls_name} #{prefix}-scroll {{
        height: 1fr;
    }}
    {cls_name} #{prefix}-content {{
        height: auto;
    }}
    {cls_name} #{prefix}-footer {{
        height: auto;
    }}
    """


def dialog_modal_css(
    cls_name: str,
    prefix: str,
    *,
    width: int = 70,
    border_color: str = "$accent",
    max_height: str | None = None,
    body_margin_bottom: int = 0,
    footer_height: str = "auto",
) -> str:
    """Compact confirmation/consent dialog modal CSS (`#{prefix}-box`, `-body`, `-footer`)."""
    mh_rule = f"\n        max-height: {max_height};" if max_height else ""
    mb_rule = f"\n        margin-bottom: {body_margin_bottom};" if body_margin_bottom else ""
    return f"""
    {cls_name} {{
        align: center middle;
    }}
    {cls_name} > #{prefix}-box {{
        width: {width};
        max-width: 96%;
        height: auto;{mh_rule}
        border: heavy {border_color};
        padding: 1 2;
        background: $surface;
    }}
    {cls_name} #{prefix}-body {{
        height: auto;{mb_rule}
    }}
    {cls_name} #{prefix}-footer {{
        height: {footer_height};
    }}
    """
