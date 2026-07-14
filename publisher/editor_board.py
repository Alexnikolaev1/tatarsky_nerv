"""
publisher/editor_board.py
Локальная HTML-доска выпуска: В номер / Вестник / Карантин / События.
Открывается в браузере — без сервера.
"""
from __future__ import annotations

import html
import json
import logging
import os
from datetime import datetime
from typing import List, Optional

logger = logging.getLogger("tatarsky_nerv")


_BOARD_CSS = """
:root {
  --bg: #f3efe6;
  --ink: #1a1a1a;
  --muted: #5c574e;
  --accent: #8b1e1e;
  --ok: #1f6b3a;
  --warn: #9a6b00;
  --card: #fffcf5;
  --line: #d9d2c3;
}
* { box-sizing: border-box; }
body {
  margin: 0; font-family: "Georgia", "Times New Roman", serif;
  background:
    radial-gradient(ellipse at top, #fff9ef 0%, transparent 55%),
    linear-gradient(180deg, #efe8da, var(--bg));
  color: var(--ink);
}
header {
  padding: 28px 32px 12px; border-bottom: 3px solid var(--accent);
  background: rgba(255,252,245,.92); position: sticky; top: 0; backdrop-filter: blur(6px);
}
header h1 { margin: 0; font-size: 28px; letter-spacing: .02em; }
header .meta { color: var(--muted); margin-top: 6px; font-size: 14px; }
.layout { display: grid; grid-template-columns: 1.2fr 1fr; gap: 20px; padding: 20px 24px 48px; }
@media (max-width: 980px) { .layout { grid-template-columns: 1fr; } }
section h2 {
  font-size: 18px; text-transform: uppercase; letter-spacing: .08em;
  border-bottom: 1px solid var(--line); padding-bottom: 8px;
}
.card {
  background: var(--card); border: 1px solid var(--line);
  padding: 14px 16px; margin: 10px 0; border-radius: 2px;
}
.card h3 { margin: 0 0 6px; font-size: 17px; }
.badge {
  display: inline-block; font-family: system-ui, sans-serif; font-size: 11px;
  padding: 2px 7px; border-radius: 999px; margin-right: 6px; border: 1px solid var(--line);
}
.badge.ok { color: var(--ok); border-color: #b7e0c4; background: #eef8f1; }
.badge.warn { color: var(--warn); border-color: #efd59a; background: #fff7e4; }
.badge.bad { color: var(--accent); border-color: #e2b4b4; background: #fbebieb; background: #fbeaea; }
.muted { color: var(--muted); font-size: 13px; }
.timeline { margin: 8px 0 0; padding-left: 16px; }
.timeline li { margin: 4px 0; font-size: 13px; }
.conflict { color: var(--accent); font-weight: bold; font-size: 13px; margin-top: 8px; }
.actions { margin-top: 10px; font-family: system-ui, sans-serif; font-size: 12px; color: var(--muted); }
code { background: #efe8da; padding: 1px 5px; }
"""


def _badge(item) -> str:
    if getattr(item, "quarantined", False):
        return '<span class="badge bad">карантин</span>'
    if item.verified:
        return '<span class="badge ok">ok</span>'
    if item.needs_review:
        return '<span class="badge warn">проверка</span>'
    return '<span class="badge">черновик</span>'


def _item_card(item, show_cmd: bool = True) -> str:
    title = html.escape(item.generated_headline or item.title)
    summary = html.escape((item.summary or item.text or "")[:280])
    reason = html.escape(
        getattr(item, "review_reason", None)
        or getattr(item, "quarantine_reason", None)
        or ""
    )
    cat = html.escape(item.category or "—")
    src = html.escape(item.source_name)
    url = html.escape(item.url or "#")
    cmd = ""
    if show_cmd:
        cmd = (
            f'<div class="actions">Решение: '
            f'<code>python editor.py decide {item.id} publish</code> · '
            f'<code>hold</code> · <code>reject</code></div>'
        )
    reason_html = f'<div class="conflict">{reason}</div>' if reason else ""
    return f"""
    <article class="card">
      <div>{_badge(item)}<span class="muted">{cat} · {src}</span></div>
      <h3><a href="{url}" target="_blank" rel="noopener">{title}</a></h3>
      <p>{summary}</p>
      {reason_html}
      {cmd}
    </article>
    """


def _event_card(ev) -> str:
    d = ev.to_dict() if hasattr(ev, "to_dict") else ev
    title = html.escape(d.get("headline") or "")
    badges = []
    if d.get("conflicts"):
        badges.append('<span class="badge bad">конфликт</span>')
    if d.get("confirmed"):
        badges.append('<span class="badge ok">confirmed</span>')
    if d.get("quarantined"):
        badges.append('<span class="badge warn">карантин</span>')
    timeline = "".join(
        f"<li><strong>{html.escape(t['source'])}</strong> · "
        f"{html.escape(str(t.get('at',''))[:16])} — {html.escape(t.get('title',''))}</li>"
        for t in d.get("timeline") or []
    )
    conflicts = "".join(
        f'<div class="conflict">{html.escape(c.get("detail",""))}</div>'
        for c in d.get("conflicts") or []
    )
    return f"""
    <article class="card">
      <div>{''.join(badges)}<span class="muted">{html.escape(d.get('primary_source',''))}</span></div>
      <h3>{title}</h3>
      <ul class="timeline">{timeline}</ul>
      {conflicts}
    </article>
    """


def build_editor_board(
    items: List,
    events: List,
    output_dir: str,
    newspaper_name: str,
    run_date: datetime,
    health: Optional[dict] = None,
    silent_sources: Optional[list] = None,
) -> str:
    os.makedirs(output_dir, exist_ok=True)
    in_issue = [i for i in items if not i.quarantined and not i.is_official_bulletin]
    bulletin = [i for i in items if i.is_official_bulletin]
    quarantine = [i for i in items if i.quarantined]

    silent_html = ""
    if silent_sources:
        rows = "".join(
            f"<li><strong>{html.escape(s['source_name'])}</strong> — "
            f"fail×{s.get('fail_streak',0)}, last_ok={html.escape(str(s.get('last_ok_at') or '—'))}</li>"
            for s in silent_sources[:12]
        )
        silent_html = f'<section><h2>Источники молчат</h2><ul>{rows}</ul></section>'

    health = health or {}
    meta = (
        f"{run_date.strftime('%d.%m.%Y %H:%M')} · "
        f"в номере {len(in_issue)} · карантин {len(quarantine)} · "
        f"офиц. {health.get('official_count', '—')}"
    )

    body = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Доска выпуска — {html.escape(newspaper_name)}</title>
<style>{_BOARD_CSS}</style>
</head>
<body>
<header>
  <h1>{html.escape(newspaper_name)} · доска выпуска</h1>
  <div class="meta">{html.escape(meta)}</div>
</header>
<div class="layout">
  <div>
    <section>
      <h2>В номер</h2>
      {''.join(_item_card(i) for i in in_issue) or '<p class="muted">Пусто</p>'}
    </section>
    <section>
      <h2>Официальный вестник</h2>
      {''.join(_item_card(i, show_cmd=False) for i in bulletin) or '<p class="muted">Нет</p>'}
    </section>
  </div>
  <div>
    <section>
      <h2>Карантин</h2>
      {''.join(_item_card(i) for i in quarantine) or '<p class="muted">Чисто</p>'}
    </section>
    <section>
      <h2>События</h2>
      {''.join(_event_card(e) for e in events) or '<p class="muted">Нет кластеров</p>'}
    </section>
    {silent_html}
  </div>
</div>
<script type="application/json" id="board-data">{html.escape(json.dumps({
    "items": len(items), "quarantine": len(quarantine), "events": len(events)
}, ensure_ascii=False))}</script>
</body>
</html>
"""
    path = os.path.join(output_dir, f"editor_board_{run_date.strftime('%Y-%m-%d_%H%M')}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    # стабильный «последний» указатель
    latest = os.path.join(output_dir, "editor_board_latest.html")
    with open(latest, "w", encoding="utf-8") as f:
        f.write(body)
    logger.info("Доска редактора: %s", path)
    return path
