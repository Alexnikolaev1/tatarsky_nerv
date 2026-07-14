"""
publisher/social_cards.py
Генерация PNG-карточек 1080x1080 для соцсетей (ТЗ п.4.4).

Тёмный фон + логотип газеты (текстовый, если файла логотипа нет) +
заголовок + ключевая цифра + геометка. Работает без внешних сетевых
зависимостей — только Pillow, поэтому не требует fallback-режима.
"""
from __future__ import annotations

import logging
import os
import textwrap
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("tatarsky_nerv")

CARD_SIZE = (1080, 1080)
BG_COLOR = (18, 18, 22)
ACCENT_COLOR = (220, 50, 50)
TEXT_COLOR = (240, 240, 240)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    candidates = [
        # Windows
        os.path.join(windir, "Fonts", "arialbd.ttf" if bold else "arial.ttf"),
        os.path.join(windir, "Fonts", "segoeuib.ttf" if bold else "segoeui.ttf"),
        # Linux
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def build_social_card(item, output_dir: str, newspaper_name: str, logo_path: Optional[str] = None) -> str:
    os.makedirs(output_dir, exist_ok=True)
    img = Image.new("RGB", CARD_SIZE, BG_COLOR)
    draw = ImageDraw.Draw(img)

    # Логотип (изображение, если передано, иначе текст)
    if logo_path and os.path.exists(logo_path):
        logo = Image.open(logo_path).convert("RGBA").resize((220, 60))
        img.paste(logo, (50, 40), logo)
    else:
        font_logo = _load_font(34, bold=True)
        draw.text((50, 40), newspaper_name.upper(), font=font_logo, fill=ACCENT_COLOR)

    # Заголовок (перенос по словам)
    headline = item.generated_headline or item.title
    font_title = _load_font(56, bold=True)
    wrapped = textwrap.wrap(headline, width=24)
    y = 220
    for line in wrapped[:6]:
        draw.text((50, y), line, font=font_title, fill=TEXT_COLOR)
        y += 68

    # Ключевая цифра (если есть)
    if item.numbers_found:
        font_number = _load_font(90, bold=True)
        draw.text((50, y + 30), item.numbers_found[0], font=font_number, fill=ACCENT_COLOR)
        y += 150

    # Геометка внизу
    location = item.matched_toponyms[0] if item.matched_toponyms else item.source_name
    font_geo = _load_font(32)
    draw.text((50, CARD_SIZE[1] - 90), f"📍 {location}", font=font_geo, fill=TEXT_COLOR)

    filename = f"card_{item.id}.png"
    output_path = os.path.join(output_dir, filename)
    img.save(output_path, "PNG")
    item.social_card_path = output_path
    return output_path


def build_all_social_cards(items: List, output_dir: str, newspaper_name: str) -> List[str]:
    paths = []
    for item in items:
        try:
            paths.append(build_social_card(item, output_dir, newspaper_name))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось создать соц-карточку для '%s': %s", item.title[:50], exc)
    return paths
