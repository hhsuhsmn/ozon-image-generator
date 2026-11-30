"""Photographic layouts, with source geometry recorded for each Ozon card."""

import math
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageOps

WIDTH, HEIGHT = 900, 1200


@dataclass(frozen=True)
class Theme:
    paper: str
    ink: str
    muted: str
    accent: str
    surface: str
    deep: str
    stripe: str
    highlight: str
    highlight_ink: str


THEMES = {
    "neutral": Theme("#F8F0E3", "#1B2D4C", "#525D72", "#314E77", "#EBDAC3",
                     "#152E56", "#3868A0", "#FFBC56", "#222739"),
    "ink": Theme("#EFF4FB", "#172C51", "#425975", "#315789", "#D6E4F7",
                 "#142B53", "#3467A5", "#AEEBFF", "#152C50"),
    "warm": Theme("#FFF0DF", "#542C27", "#71534A", "#AD502A", "#F7DCC4",
                  "#562E32", "#A45141", "#FFC36D", "#472725"),
}


def normalized_box(value, *, detail=False):
    if (not isinstance(value, list) or len(value) != 4
            or any(type(number) not in (int, float) or not math.isfinite(number) or not 0 <= number <= 1000
                   for number in value)):
        return None
    x0, y0, x1, y1 = map(round, value)
    width, height = x1 - x0, y1 - y0
    minimum, maximum = (130, 720) if detail else (115, 1000)
    if not minimum <= width <= maximum or not minimum <= height <= maximum:
        return None
    return [x0, y0, x1, y1]


def pixels(box, size):
    w, h = size
    return tuple(round(v * scale / 1000) for v, scale in zip(box, (w, h, w, h)))


def bounding_fit(size, aspect, box, target_subject=None):
    """Fit a crop while retaining the visible subject and its surrounding margin."""
    sw, sh = size
    width = min(sw, round(sh * aspect))
    height = min(sh, round(sw / aspect))
    if box and (box[2] - box[0] > width or box[3] - box[1] > height):
        return None
    if box and target_subject:
        body_width, body_height = box[2] - box[0], box[3] - box[1]
        desired = round(max(body_width / target_subject, body_height * aspect * 1.10))
        if 0 < desired < width:
            width, height = desired, round(desired / aspect)
    cx, cy = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) if box else (sw / 2, sh / 2)
    x = max(0, min(sw - width, round(cx - width / 2)))
    y = max(0, min(sh - height, round(cy - height / 2)))
    return x, y, x + width, y + height


def place_photo(canvas, source, slot, *, matte, mode="contain", body=None, detail=None, target_subject=None):
    x0, y0, x1, y1 = slot
    available = x1 - x0, y1 - y0
    source_size = source.size
    body = pixels(body, source_size) if body else None
    crop = (0, 0, *source_size)
    if mode == "detail" and detail:
        crop = pixels(detail, source_size)
        source = source.crop(crop)
        inset = bounding_fit(source.size, available[0] / available[1], None)
        source = source.crop(inset)
        crop = tuple(a + b for a, b in zip(inset, (crop[0], crop[1], crop[0], crop[1])))
    elif mode == "cover":
        fitted = bounding_fit(source.size, available[0] / available[1], body, target_subject)
        if fitted:
            crop = fitted
            source = source.crop(crop)
    placed = ImageOps.contain(source, available, Image.Resampling.LANCZOS)
    offset = x0 + (available[0] - placed.width) // 2, y0 + (available[1] - placed.height) // 2
    if matte:
        ImageDraw.Draw(canvas).rectangle(slot, fill=matte)
    canvas.alpha_composite(placed, offset)
    sx, sy = placed.width / source.width, placed.height / source.height
    mapped = None
    if body:
        mapped = [round(offset[0] + (v - crop[0]) * sx) for v in (body[0], body[2])]
        mapped = [mapped[0], round(offset[1] + (body[1] - crop[1]) * sy),
                  mapped[1], round(offset[1] + (body[3] - crop[1]) * sy)]
        photo = (*offset, offset[0] + placed.width, offset[1] + placed.height)
        if not (photo[0] <= mapped[0] < mapped[2] <= photo[2] and photo[1] <= mapped[1] < mapped[3] <= photo[3]):
            mapped = None
    return {"source_crop_px": list(crop), "placed_photo_px": [*offset, offset[0] + placed.width, offset[1] + placed.height],
            "subject_box_px": mapped}


def display_dimensions(measures, fact):
    groups = sorted(measures(fact["ru"]))
    if len(groups) != 1:
        return None
    numbers, unit = groups[0]
    unit = {"cm": "см", "mm": "мм", "m": "м"}.get(unit)
    if unit is None:
        return None
    numbers = tuple(number.replace(".", ",") for number in numbers)
    return {"values": numbers, "unit": unit, "footnote": " × ".join(numbers) + " " + unit}


def arrow(draw, p, q, color, width=3, tip=13):
    draw.line((p, q), fill=color, width=width)
    angle = math.atan2(q[1] - p[1], q[0] - p[0])
    for position, direction in ((q, angle), (p, angle + math.pi)):
        wings = [(position[0] - tip * math.cos(direction + d), position[1] - tip * math.sin(direction + d))
                 for d in (-.48, .48)]
        draw.polygon([position, *wings], fill=color)


def axis_label(draw, center, label, font, theme):
    face = font(28, True)
    width = draw.textlength(label, font=face)
    x, y = center
    draw.rounded_rectangle((x - width / 2 - 10, y - 19, x + width / 2 + 10, y + 19), radius=8, fill=theme.paper)
    draw.text(center, label, font=face, anchor="mm", fill=theme.ink)


def dimension_arrows(draw, mapped, dimensions, card, font, theme):
    if not mapped or not dimensions or card.get("axes") != "width_height":
        return []
    values = dimensions["values"]
    if len(values) != 2 or values[0] != values[1]:
        return []
    x0, y0, x1, y1 = mapped
    bottom, right = 1002, 790
    if x1 - x0 < 140 or y1 - y0 < 140 or x1 > right - 28 or y1 > bottom - 28:
        return []
    for x in (x0, x1):
        draw.line((x, y1 + 8, x, bottom + 10), fill=theme.muted, width=2)
    for y in (y0, y1):
        draw.line((x1 + 8, y, right + 12, y), fill=theme.muted, width=2)
    arrow(draw, (x0, bottom), (x1, bottom), theme.accent)
    arrow(draw, (right, y0), (right, y1), theme.accent)
    horizontal, vertical = (value + " " + dimensions["unit"] for value in values)
    axis_label(draw, ((x0 + x1) // 2, bottom), horizontal, font, theme)
    axis_label(draw, (right, (y0 + y1) // 2), vertical, font, theme)
    return [{"axis": "width", "label": horizontal, "start": [x0, bottom], "end": [x1, bottom]},
            {"axis": "height", "label": vertical, "start": [right, y0], "end": [right, y1]}]


def header(draw, theme, height):
    draw.rectangle((0, 0, WIDTH, height), fill=theme.deep)
    draw.polygon([(638, 0), (900, 0), (900, height), (801, height)], fill=theme.stripe)
    draw.polygon([(802, 0), (900, 0), (900, 185), (866, 122)], fill=theme.highlight)
    draw.polygon([(714, 0), (751, 0), (900, height), (865, height)], fill=theme.accent)


def zoom_inset(canvas, source, detail, placement, theme):
    if not detail:
        return
    x0, y0, x1, y1 = pixels(detail, source.size)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    radius = round(min(x1 - x0, y1 - y0) * .23)
    box = (cx - radius, cy - radius, cx + radius, cy + radius)
    tile = source.crop(box).resize((238, 238), Image.Resampling.LANCZOS)
    circle = Image.new("L", tile.size)
    ImageDraw.Draw(circle).ellipse((0, 0, 237, 237), fill=255)
    ring = ImageDraw.Draw(canvas)
    sx0, sy0, sx1, sy1 = placement["source_crop_px"]
    px0, py0, px1, py1 = placement["placed_photo_px"]
    x = round(px0 + (cx - sx0) * (px1 - px0) / (sx1 - sx0))
    y = round(py0 + (cy - sy0) * (py1 - py0) / (sy1 - sy0))
    ring.line([(x, y), (590, 697), (690, 697)], fill=theme.highlight, width=5)
    ring.ellipse((x - 8, y - 8, x + 8, y + 8), fill=theme.highlight)
    ring.ellipse((598, 631, 862, 895), fill=theme.deep)
    ring.ellipse((593, 626, 855, 888), fill=theme.highlight)
    canvas.paste(tile, (605, 638), circle)
    return list(box)


def render(card, facts, asset, target, palette, backdrop, *, font, fit_text, measures):
    theme = THEMES[palette]
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), theme.paper)
    draw = ImageDraw.Draw(canvas)
    with Image.open(asset) as opened:
        source = opened.convert("RGBA")
    if backdrop:
        with Image.open(backdrop) as background:
            background = ImageOps.fit(background.convert("RGBA"), canvas.size)
        canvas.alpha_composite(Image.blend(canvas, background, .13))
    claims = [facts[key] for key in card["claims"]]
    kind = card["kind"]
    art = {"layout": None, "axes": [], "rendered_text": [], "claims": list(card["claims"])}

    def text(y, value, size, *, x=60, width=780, bold=False, lines=2, color=None, align="left"):
        content, face = fit_text(draw, value, size, width, bold=bold, max_lines=lines)
        draw.multiline_text((x, y), content, font=face, fill=color or theme.ink, spacing=7, align=align)
        art["rendered_text"].append(value)
        return draw.multiline_textbbox((x, y), content, font=face, spacing=7)[3]

    def captions(y, items, *, x=60, width=780, size=35, color=None):
        for item in items:
            y = text(y, item["ru"], size, x=x, width=width, color=color) + 12
        return y

    def badge(value, x, y, size, *, maximum=740, fill=None, ink=None, padding=21):
        content, face = fit_text(draw, value, size, maximum - 2 * padding, bold=True, max_lines=1)
        text_box = draw.textbbox((0, 0), content, font=face)
        h = text_box[3] - text_box[1] + 27
        w = math.ceil(draw.textlength(content, font=face)) + 2 * padding
        draw.rounded_rectangle((x + 5, y + 6, x + w + 5, y + h + 6), radius=17, fill=theme.deep)
        draw.rounded_rectangle((x, y, x + w, y + h), radius=17, fill=fill or theme.highlight)
        draw.text((x + padding, y + 13 - text_box[1]), content, font=face, fill=ink or theme.highlight_ink)
        art["rendered_text"].append(value)
        return y + h

    if kind == "hero":
        match = next(((key, spec) for key, item in facts.items()
                      if item["kind"] == "size" and (spec := display_dimensions(measures, item))), None)
        material = next(((key, item["ru"]) for key, item in facts.items()
                         if item["kind"] == "material" and key not in art["claims"]), None) if not match else None
        body = card.get("body_box")
        placement = place_photo(canvas, source, (0, 239, WIDTH, 1076 if material else HEIGHT), matte=None,
                                mode="cover" if body else "contain", body=body, target_subject=.73)
        header(draw, theme, 238)
        text(32, card["headline"].upper(), 78, x=49, width=700, bold=True, color="#FFFFFF")
        if claims:
            badge(claims[0]["ru"], 49, 212, 32, maximum=810, fill=theme.paper, ink=theme.ink)
        if match:
            key, spec = match
            mapped = placement["subject_box_px"]
            y = max(1015, mapped[3] + 18) if mapped else 1064
            if y <= 1105:
                badge(spec["footnote"], 50, y, 63, maximum=700)
                art["claims"].append(key)
        elif material:
            key, label = material
            draw.rectangle((0, 1077, WIDTH, HEIGHT), fill=theme.paper)
            badge(label, 49, 1090, 39, maximum=800)
            art["claims"].append(key)
        art["layout"] = "retail_hero_bands"
    elif kind == "detail":
        placement = place_photo(canvas, source, (0, 178, WIDTH, 872), matte=theme.surface,
                                mode="detail" if card.get("detail_box") else "contain", detail=card.get("detail_box"))
        header(draw, theme, 177)
        text(36, card["headline"].upper(), 61, x=50, width=700, bold=True, color="#FFFFFF")
        art["inset_crop_px"] = zoom_inset(canvas, source, card.get("detail_box"), placement, theme)
        draw.rectangle((0, 898, WIDTH, HEIGHT), fill=theme.deep)
        draw.polygon([(661, 898), (900, 898), (900, HEIGHT), (780, HEIGHT)], fill=theme.stripe)
        draw.rectangle((52, 963, 62, 1058), fill=theme.highlight)
        text(974, claims[0]["ru"], 52, x=84, width=700, bold=True, color="#FFFFFF")
        art["layout"] = "retail_detail_zoom" if art["inset_crop_px"] else "retail_detail_photo"
    elif kind == "size":
        dimensions = display_dimensions(measures, next(item for item in claims if item["kind"] == "size"))
        header(draw, theme, 227)
        text(35, card["headline"].upper(), 61, x=51, width=705, bold=True, lines=1, color="#FFFFFF")
        if dimensions:
            badge(dimensions["footnote"], 52, 114, 68, maximum=740)
        else:
            captions(120, claims[:1], size=39, color="#FFFFFF")
        draw.rounded_rectangle((27, 251, 875, 1040), radius=30, fill="#FFFAF2", outline=theme.surface, width=2)
        placement = place_photo(canvas, source, (56, 278, 736, 958), matte=theme.surface, mode="contain",
                                body=card.get("body_box"))
        art["axes"] = dimension_arrows(draw, placement["subject_box_px"], dimensions, card, font, theme)
        art["rendered_text"].extend(axis["label"] for axis in art["axes"])
        if dimensions:
            size_fact = next(item for item in claims if item["kind"] == "size")
            tail = size_fact["ru"].partition("(")[2].rstrip(")").strip()
            if tail:
                draw.rounded_rectangle((33, 1060, 870, 1165), radius=25, fill=theme.deep)
                draw.rectangle((57, 1089, 64, 1133), fill=theme.highlight)
                captions(1084, [{"ru": tail[0].upper() + tail[1:]}], x=87, width=752, size=35, color="#FFFFFF")
        art["layout"] = "retail_size_diagram" if art["axes"] else "retail_size_specification"
    elif kind == "scene":
        placement = place_photo(canvas, source, (0, 0, WIDTH, 1007), matte=None, mode="cover",
                                body=card.get("body_box"))
        draw.rectangle((0, 960, WIDTH, HEIGHT), fill=theme.deep)
        draw.polygon([(743, 960), (900, 960), (900, HEIGHT), (812, HEIGHT)], fill=theme.stripe)
        draw.rectangle((52, 947, 207, 958), fill=theme.highlight)
        end = text(989, card["headline"].upper(), 46, x=52, width=750, bold=True, color="#FFFFFF")
        captions(end + 9, claims[:1], x=52, width=736, size=30, color="#FFFFFF")
        art["layout"] = "retail_scene"
    else:
        header(draw, theme, 202)
        text(38, card["headline"].upper(), 60, x=51, width=720, bold=True, color="#FFFFFF")
        placement = place_photo(canvas, source, (33, 225, 867, 893), matte=theme.surface,
                                mode="detail" if card.get("detail_box") else "contain",
                                body=card.get("body_box"), detail=card.get("detail_box"))
        for index, item in enumerate(claims):
            y = 920 + index * 117
            draw.rounded_rectangle((33, y, 867, y + 103), radius=18, fill=theme.deep)
            draw.rounded_rectangle((49, y + 23, 59, y + 80), radius=5, fill=theme.highlight)
            text(y + 20, item["ru"], 34, x=83, width=746, color="#FFFFFF", bold=True)
        art["layout"] = "retail_benefit" if kind == "benefit" else "retail_function"
    art.update(placement)
    if art["subject_box_px"]:
        x0, y0, x1, y1 = art["subject_box_px"]
        art["subject_width_pct"] = round((x1 - x0) * 100 / WIDTH)
        art["subject_height_pct"] = round((y1 - y0) * 100 / HEIGHT)
    canvas.convert("RGB").save(target, quality=95, subsampling=0)
    return art
