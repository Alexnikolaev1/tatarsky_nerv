"""
publisher/docx_builder.py
Сборка итогового DOCX-выпуска "под газету" (ТЗ п.4.1).

Структура документа:
  - Шапка с названием газеты, датой и временем выпуска.
  - Колонка редактора (автосводка "Сегодня в номере").
  - Блок "Официальный вестник" (без сокращений — для решений МЧС/администраций).
  - Рубрики по порядку, внутри каждой — новости, отсортированные по приоритету.
  - Для каждой новости: заголовок, геометка+время, лид, детали, QR-код на
    оригинал, метка достоверности.
  - Колонтитулы с названием газеты и номером выпуска.
"""
from __future__ import annotations

import io
import logging
import os
from datetime import datetime
from typing import List

import qrcode
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, Inches, RGBColor
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

logger = logging.getLogger("tatarsky_nerv")

CATEGORY_ORDER = ["ЧП", "Криминал", "Власть", "Земля", "Люди", "Ну и ну", "Соседний рубеж", "Прочее"]


def _set_footer_with_page_number(document: Document, newspaper_name: str, issue_number: int):
    section = document.sections[0]
    footer = section.footer
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"{newspaper_name} · Выпуск №{issue_number} · стр. ")
    run.font.size = Pt(9)

    # Поле номера страницы (PAGE)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")

    run2 = p.add_run()
    run2._r.append(fld_begin)
    run2._r.append(instr)
    run2._r.append(fld_end)


def _generate_qr_image_bytes(url: str) -> bytes:
    qr = qrcode.QRCode(box_size=4, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.read()


def _add_news_block(document: Document, item, tmp_dir: str):
    # Заголовок
    p_title = document.add_paragraph()
    run_title = p_title.add_run(item.generated_headline or item.title)
    run_title.bold = True
    run_title.font.size = Pt(14)

    # Геометка и время
    location = item.matched_toponyms[0] if item.matched_toponyms else item.source_name
    when = item.published_at.strftime("%d.%m.%Y %H:%M") if item.published_at else "дата уточняется"
    p_meta = document.add_paragraph()
    run_meta = p_meta.add_run(f"{location} · {when}")
    run_meta.italic = True
    run_meta.font.size = Pt(10)
    run_meta.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    # Лид + детали
    lead = item.summary or item.text[:200]
    p_lead = document.add_paragraph()
    p_lead.add_run(lead).font.size = Pt(11)

    # Таблица: текст слева, QR справа (для компактной вёрстки в колонку)
    table = document.add_table(rows=1, cols=2)
    table.columns[0].width = Inches(4.6)
    table.columns[1].width = Inches(1.2)
    cell_text, cell_qr = table.rows[0].cells

    cell_text.width = Inches(4.6)
    detail_p = cell_text.paragraphs[0]
    detail_p.add_run(item.text[:400] + ("…" if len(item.text) > 400 else "")).font.size = Pt(10)

    status = getattr(item, "verification_status", "")
    if status == "confirmed" or (item.verified and item.source_type not in ("telegram", "vk")):
        verdict = "✅ Подтверждено"
    elif status == "official":
        verdict = "✅ Официальный источник"
    elif status == "related_official":
        verdict = "🔗 Есть смежное офиц. сообщение — нужна проверка"
    elif status == "synthetic":
        verdict = "🧪 Синтетика / демо — не публиковать"
    elif item.needs_review:
        verdict = "⚠️ Требуется проверка"
    else:
        verdict = "✅ Подтверждено" if item.verified else "⚠️ Требуется проверка"
    if getattr(item, "quarantined", False):
        verdict = "🔒 Карантин · " + verdict
    if getattr(item, "cluster_size", 1) and item.cluster_size > 1:
        sources = ", ".join(item.cluster_sources[:4])
        verdict += f" · {item.cluster_size} источника(ов): {sources}"
    verdict_run = detail_p.add_run(f"\n{verdict}")
    verdict_run.bold = True
    verdict_run.font.size = Pt(9)
    ok = "✅" in verdict and "Карантин" not in verdict
    verdict_run.font.color.rgb = RGBColor(0x0, 0x80, 0x0) if ok else RGBColor(0xB0, 0x00, 0x00)

    cell_qr.width = Inches(1.2)
    try:
        qr_bytes = _generate_qr_image_bytes(item.url)
        qr_path = os.path.join(tmp_dir, f"qr_{item.id}.png")
        with open(qr_path, "wb") as f:
            f.write(qr_bytes)
        item.qr_path = qr_path
        qr_paragraph = cell_qr.paragraphs[0]
        qr_run = qr_paragraph.add_run()
        qr_run.add_picture(qr_path, width=Inches(1.0))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось вставить QR-код для '%s': %s", item.title[:50], exc)

    document.add_paragraph()  # интервал между новостями


def _add_official_bulletin(document: Document, items: List):
    bulletin_items = [i for i in items if i.is_official_bulletin]
    if not bulletin_items:
        return
    heading = document.add_heading("Официальный вестник", level=1)
    for run in heading.runs:
        run.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

    for item in bulletin_items:
        p = document.add_paragraph()
        p.add_run(item.title).bold = True
        p2 = document.add_paragraph()
        when = item.published_at.strftime("%d.%m.%Y %H:%M") if item.published_at else "уточняется"
        p2.add_run(f"Вступает в силу / дата события: {when}").italic = True
        p3 = document.add_paragraph()
        p3.add_run(item.text)  # без сокращений, как требует ТЗ
        document.add_paragraph()


def build_docx_issue(
    items: List,
    newspaper_name: str,
    output_dir: str,
    issue_date: datetime,
    issue_number: int = 1,
    negativity_warning: bool = False,
) -> str:
    os.makedirs(output_dir, exist_ok=True)
    tmp_dir = os.path.join(output_dir, "_tmp_qr")
    os.makedirs(tmp_dir, exist_ok=True)

    document = Document()

    # US Letter, как рекомендовано для docx-контента с таблицами/картинками
    section = document.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)

    # Шапка
    title_p = document.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_p.add_run(f"{newspaper_name}")
    title_run.bold = True
    title_run.font.size = Pt(28)

    subtitle_p = document.add_paragraph()
    subtitle_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle_run = subtitle_p.add_run("Срочный выпуск")
    subtitle_run.font.size = Pt(14)
    subtitle_run.italic = True

    date_p = document.add_paragraph()
    date_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    date_p.add_run(issue_date.strftime("%d %B %Y г., %H:%M")).font.size = Pt(11)

    document.add_paragraph().add_run("─" * 60)

    # Колонка редактора — только некарантинные
    document.add_heading("Сегодня в номере", level=2)
    editor_p = document.add_paragraph()
    open_items = [i for i in items if not getattr(i, "quarantined", False)]
    top_headlines = sorted(open_items, key=lambda i: i.priority, reverse=True)[:5]
    summary_line = "; ".join(
        (i.generated_headline or i.title) for i in top_headlines
    ) or "подтверждённых новостей для лида нет — см. блок на проверку"
    editor_p.add_run(f"Сегодня в номере: {summary_line}.").font.size = Pt(11)

    if negativity_warning:
        warn_p = document.add_paragraph()
        warn_run = warn_p.add_run(
            "⚠️ Редакционная рекомендация: доля негативных новостей превышает 70% — "
            "рекомендуется добавить позитивный материал в рубрику «Люди» или «Ну и ну»."
        )
        warn_run.italic = True
        warn_run.font.color.rgb = RGBColor(0xB0, 0x00, 0x00)

    document.add_paragraph()

    # Официальный вестник (без сокращений)
    _add_official_bulletin(document, items)

    quarantine = [i for i in items if getattr(i, "quarantined", False) and not i.is_official_bulletin]
    main_items = [i for i in items if not getattr(i, "quarantined", False)]

    # Рубрики — только проверенная / открытая часть
    by_category = {}
    for item in main_items:
        if item.is_official_bulletin:
            continue
        by_category.setdefault(item.category or "Прочее", []).append(item)

    for category in CATEGORY_ORDER:
        cat_items = by_category.pop(category, [])
        if not cat_items:
            continue
        document.add_heading(category, level=1)
        for item in sorted(cat_items, key=lambda i: i.priority, reverse=True):
            _add_news_block(document, item, tmp_dir)

    for category, cat_items in by_category.items():
        document.add_heading(category, level=1)
        for item in sorted(cat_items, key=lambda i: i.priority, reverse=True):
            _add_news_block(document, item, tmp_dir)

    if quarantine:
        document.add_heading("На проверку редактору", level=1)
        note = document.add_paragraph()
        note.add_run(
            "Материалы из соцсетей без официального подтверждения. "
            "Не использовать в шапке и карточках до проверки."
        ).italic = True
        for item in sorted(quarantine, key=lambda i: i.priority, reverse=True):
            _add_news_block(document, item, tmp_dir)

    _set_footer_with_page_number(document, newspaper_name, issue_number)

    filename = f"{newspaper_name.replace(' ', '_')}_{issue_date.strftime('%Y-%m-%d')}.docx"
    output_path = os.path.join(output_dir, filename)
    document.save(output_path)
    logger.info("DOCX-выпуск сохранён: %s", output_path)
    return output_path
