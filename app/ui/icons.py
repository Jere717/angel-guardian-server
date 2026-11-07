from __future__ import annotations

import tkinter as tk


_SEGMENTS = {
    "home": (("line", (3, 8, 8, 3, 13, 8)), ("line", (5, 7, 5, 13, 7, 13, 7, 10, 9, 10, 9, 13, 12, 13, 12, 7))),
    "alert": (("line", (8, 2, 8, 9)), ("oval", (7.2, 11, 8.8, 12.6)), ("line", (5, 14, 11, 14))),
    "calendar": (("rect", (3, 4, 13, 14)), ("line", (3, 7, 13, 7)), ("line", (6, 2.5, 6, 5)), ("line", (10, 2.5, 10, 5)), ("line", (5.5, 9, 5.5, 10)), ("line", (8, 9, 8, 10)), ("line", (10.5, 9, 10.5, 10))),
    "schedule": (("oval", (2.5, 2.5, 13.5, 13.5)), ("line", (8, 4.5, 8, 8, 11, 9.5))),
    "list": (("line", (6, 4, 13, 4)), ("line", (6, 8, 13, 8)), ("line", (6, 12, 13, 12)), ("oval", (2.7, 3.2, 4.2, 4.7)), ("oval", (2.7, 7.2, 4.2, 8.7)), ("oval", (2.7, 11.2, 4.2, 12.7))),
    "check": (("oval", (2.5, 2.5, 13.5, 13.5)), ("line", (4.8, 8, 7, 10.2, 11.4, 5.8))),
    "audit": (("rect", (3, 2.5, 12, 13.5)), ("line", (5, 5, 10, 5)), ("line", (5, 7.5, 10, 7.5)), ("line", (5, 10, 8, 10)), ("line", (9.5, 11, 12.5, 14))),
    "map": (("poly", (2.5, 4, 6, 2.5, 10, 4, 13.5, 2.5, 13.5, 12, 10, 13.5, 6, 12, 2.5, 13.5, 2.5, 4)), ("line", (6, 2.5, 6, 12)), ("line", (10, 4, 10, 13.5))),
    "settings": (("oval", (5, 5, 11, 11)), ("oval", (6.7, 6.7, 9.3, 9.3)), ("line", (8, 2, 8, 4)), ("line", (8, 12, 8, 14)), ("line", (2, 8, 4, 8)), ("line", (12, 8, 14, 8)), ("line", (3.8, 3.8, 5.1, 5.1)), ("line", (10.9, 10.9, 12.2, 12.2)), ("line", (12.2, 3.8, 10.9, 5.1)), ("line", (5.1, 10.9, 3.8, 12.2))),
    "activity": (("line", (2, 8, 4.5, 8, 6, 4, 8.5, 12, 10, 8, 14, 8)),),
    "users": (("oval", (5.5, 2.5, 10.5, 7.5)), ("arc", (3, 6, 13, 15, 0, 180))),
    "search": (("oval", (2.5, 2.5, 9.5, 9.5)), ("line", (8.5, 8.5, 13.5, 13.5))),
    "device": (("rect", (4.5, 1.8, 11.5, 14.2)), ("line", (6.5, 3.5, 9.5, 3.5)), ("line", (7.2, 12.3, 8.8, 12.3))),
    "qr": (("rect", (2, 2, 6, 6)), ("rect", (10, 2, 14, 6)), ("rect", (2, 10, 6, 14)), ("rect", (10, 10, 12, 12)), ("line", (13, 10, 14, 10, 14, 14, 12, 14))),
    "network": (("oval", (1.8, 6.5, 4.8, 9.5)), ("oval", (11.2, 2, 14.2, 5)), ("oval", (11.2, 11, 14.2, 14)), ("line", (4.8, 7, 11.2, 4)), ("line", (4.8, 9, 11.2, 12))),
    "cloud": (("arc", (3, 6, 10, 13, 0, 180)), ("arc", (6, 3, 13, 11, 0, 180)), ("line", (3, 9.5, 13, 9.5))),
    "history": (("oval", (2.5, 2.5, 13.5, 13.5)), ("line", (8, 4.5, 8, 8, 11, 9.5)), ("line", (2, 4, 4, 4, 4, 2))),
    "security": (("poly", (8, 1.5, 13.5, 4, 13.5, 8, 12, 11, 8, 14.5, 4, 11, 2.5, 8, 2.5, 4, 8, 1.5)),),
    "save": (("poly", (3, 2, 13, 2, 14, 3, 14, 14, 2, 14, 2, 3, 3, 2)), ("rect", (5, 2.5, 11, 6)), ("rect", (5, 9, 11, 13))),
    "edit": (("poly", (3, 11, 2, 14, 5, 13, 13.5, 4.5, 11.5, 2.5, 3, 11)), ("line", (10.5, 3.5, 12.5, 5.5))),
    "delete": (("line", (3, 4, 13, 4)), ("line", (6, 2, 10, 2)), ("poly", (4, 5, 5, 14, 11, 14, 12, 5)), ("line", (7, 7, 7, 12)), ("line", (9, 7, 9, 12))),
    "warning": (("poly", (8, 2, 14, 13, 2, 13, 8, 2)), ("line", (8, 6, 8, 9)), ("oval", (7.4, 10.5, 8.6, 11.7))),
    "info": (("oval", (2.5, 2.5, 13.5, 13.5)), ("oval", (7.3, 4.5, 8.7, 5.9)), ("line", (8, 7, 8, 11))),
}


def draw_icon(
    canvas: tk.Canvas,
    name: str,
    color: str,
    *,
    x: float = 0,
    y: float = 0,
    size: int = 18,
) -> None:
    scale = size / 16
    stroke_width = max(1.35, size / 12)
    for kind, points in _SEGMENTS.get(name, _SEGMENTS["info"]):
        source_coords = points if kind in {"line", "poly"} else points[:4]
        coords = tuple(
            (point * scale + (x if index % 2 == 0 else y))
            for index, point in enumerate(source_coords)
        )
        if kind in {"line", "poly"}:
            canvas.create_line(
                *coords,
                fill=color,
                width=stroke_width,
                capstyle=tk.ROUND,
                joinstyle=tk.ROUND,
            )
        elif kind == "oval":
            canvas.create_oval(*coords, outline=color, width=stroke_width)
        elif kind == "rect":
            canvas.create_rectangle(*coords, outline=color, width=stroke_width)
        elif kind == "arc":
            canvas.create_arc(
                *coords,
                start=points[4],
                extent=points[5],
                style=tk.ARC,
                outline=color,
                width=stroke_width,
            )


def set_icon_color(canvas: tk.Canvas, color: str) -> None:
    for item in canvas.find_all():
        if canvas.type(item) == "line":
            canvas.itemconfigure(item, fill=color)
        else:
            canvas.itemconfigure(item, outline=color)


def create_icon(
    parent: tk.Misc,
    name: str,
    color: str,
    *,
    size: int = 18,
    background: str,
) -> tk.Canvas:
    canvas = tk.Canvas(
        parent,
        width=size,
        height=size,
        background=background,
        highlightthickness=0,
        borderwidth=0,
    )
    draw_icon(canvas, name, color, size=size)
    return canvas
