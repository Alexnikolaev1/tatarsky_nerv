"""
publisher/live_board.py
Рабочий стол редакции: поиск, фильтры, горячие клавиши, кнопки решений.
"""
from __future__ import annotations

import html
import json
from typing import Any, Dict, List


_CSS = """
:root{--bg:#f3efe6;--ink:#1a1a1a;--muted:#5c574e;--accent:#8b1e1e;--ok:#1f6b3a;--warn:#9a6b00;--card:#fffcf5;--line:#d9d2c3;--focus:#2a4b7c}
*{box-sizing:border-box}
body{margin:0;font-family:Georgia,"Times New Roman",serif;background:radial-gradient(ellipse at top,#fff9ef,transparent 55%),linear-gradient(180deg,#efe8da,var(--bg));color:var(--ink)}
header{padding:16px 22px 10px;border-bottom:3px solid var(--accent);background:rgba(255,252,245,.96);position:sticky;top:0;z-index:8}
.top{display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap;align-items:flex-end}
h1{margin:0;font-size:24px}
.meta{color:var(--muted);font-size:12px;margin-top:3px}
.controls{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:12px}
.controls input[type=search],.controls select{
  font-family:system-ui,sans-serif;border:1px solid var(--line);background:#fff;
  padding:7px 10px;font-size:13px;min-width:160px
}
.controls input[type=search]{min-width:220px;flex:1}
.chip{font-family:system-ui;font-size:12px;border:1px solid var(--line);background:#fff;padding:6px 10px;cursor:pointer}
.chip.active{background:var(--accent);color:#fff;border-color:var(--accent)}
.help{font-family:system-ui;font-size:11px;color:var(--muted);margin-top:8px}
button,.btn{font-family:system-ui,sans-serif;border:1px solid var(--line);background:#fff;padding:7px 12px;cursor:pointer;font-size:12px}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
button.ok{background:#eef8f1;color:var(--ok);border-color:#b7e0c4}
button.warn{background:#fff7e4;color:var(--warn)}
button.bad{background:#fbeaea;color:var(--accent)}
.layout{display:grid;grid-template-columns:1.15fr 1fr;gap:16px;padding:16px 20px 70px}
@media(max-width:980px){.layout{grid-template-columns:1fr}}
section h2{font-size:14px;letter-spacing:.08em;text-transform:uppercase;border-bottom:1px solid var(--line);padding-bottom:6px}
.card{background:var(--card);border:1px solid var(--line);padding:12px 14px;margin:10px 0;outline:none}
.card.focused{border-color:var(--focus);box-shadow:0 0 0 2px rgba(42,75,124,.18)}
.card.hidden{display:none}
.card h3{margin:0 0 6px;font-size:16px}
.badge{display:inline-block;font-family:system-ui;font-size:10px;padding:2px 7px;border-radius:999px;margin-right:5px;border:1px solid var(--line)}
.badge.ok{color:var(--ok);background:#eef8f1;border-color:#b7e0c4}
.badge.warn{color:var(--warn);background:#fff7e4;border-color:#efd59a}
.badge.bad{color:var(--accent);background:#fbeaea;border-color:#e2b4b4}
.muted{color:var(--muted);font-size:12px}
.conflict{color:var(--accent);font-size:13px;margin-top:6px;white-space:pre-wrap}
.actions{display:flex;gap:6px;margin-top:10px;flex-wrap:wrap}
.timeline{margin:6px 0 0;padding-left:16px;font-size:12px}
.prov{font-size:12px;background:#efe8da;padding:8px;margin-top:8px}
.toast{position:fixed;right:16px;bottom:16px;background:#1a1a1a;color:#fff;padding:10px 14px;font-family:system-ui;font-size:13px;opacity:0;transition:.25s;z-index:9}
.diag{background:#fff7e4;border:1px solid #efd59a;padding:12px 14px;margin:12px 20px 0}
.diag ul{margin:8px 0 0;padding-left:18px;font-family:system-ui;font-size:12px}
.diag li{margin:4px 0}
.toast.show{opacity:1}
.audit{font-family:system-ui;font-size:12px;max-height:220px;overflow:auto}
.audit div{border-bottom:1px solid var(--line);padding:6px 0}
.count{font-family:system-ui;font-size:12px;color:var(--muted)}
"""


def _esc(s: Any) -> str:
    return html.escape("" if s is None else str(s))


def render_live_board_html(state: Dict[str, Any], live: bool = True) -> str:
    items: List[dict] = state.get("items") or []
    events: List[dict] = state.get("events") or []
    audit: List[dict] = state.get("audit") or []
    silent = state.get("silent_sources") or []
    health = state.get("health") or {}
    name = state.get("newspaper_name") or "Татарская правда"
    run_date = state.get("run_date") or ""

    cats = sorted({(i.get("category") or "Прочее") for i in items})
    cat_opts = "".join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in cats)

    in_issue = [i for i in items if not i.get("quarantined") and not i.get("is_official_bulletin")]
    bulletin = [i for i in items if i.get("is_official_bulletin")]
    quarantine = [i for i in items if i.get("quarantined")]

    def badges(i):
        b = []
        if i.get("quarantined"):
            b.append('<span class="badge bad">карантин</span>')
        elif i.get("verified"):
            b.append('<span class="badge ok">ok</span>')
        elif i.get("needs_review"):
            b.append('<span class="badge warn">проверка</span>')
        if i.get("editorial_decision"):
            b.append(f'<span class="badge">{_esc(i["editorial_decision"])}</span>')
        if (i.get("fact_ledger") or {}).get("disputes"):
            b.append('<span class="badge bad">спор</span>')
        return "".join(b)

    def data_attrs(i):
        blob = " ".join([
            i.get("headline") or "",
            i.get("summary") or "",
            i.get("source_name") or "",
            i.get("category") or "",
            i.get("review_reason") or "",
        ]).lower()
        status = "quarantine" if i.get("quarantined") else (
            "bulletin" if i.get("is_official_bulletin") else "issue"
        )
        if i.get("verified"):
            trust = "verified"
        elif i.get("needs_review") or i.get("quarantined"):
            trust = "review"
        else:
            trust = "other"
        dispute = "1" if (i.get("fact_ledger") or {}).get("disputes") else "0"
        return (
            f'data-id="{_esc(i["id"])}" data-status="{status}" data-trust="{trust}" '
            f'data-cat="{_esc(i.get("category") or "Прочее")}" data-dispute="{dispute}" '
            f'data-search="{_esc(blob)}"'
        )

    def item_card(i, buttons=True):
        reason = i.get("review_reason") or i.get("quarantine_reason") or ""
        dispute = i.get("dispute_brief") or ""
        btns = ""
        if live and buttons:
            nid = _esc(i["id"])
            btns = f"""
            <div class="actions">
              <button class="ok" data-act="publish" onclick="decide('{nid}','publish')">Publish · P</button>
              <button class="warn" data-act="hold" onclick="decide('{nid}','hold')">Hold · H</button>
              <button class="bad" data-act="reject" onclick="decide('{nid}','reject')">Reject · R</button>
            </div>"""
        extra = ""
        if reason:
            extra += f'<div class="conflict">{_esc(reason)}</div>'
        if dispute and dispute != reason:
            extra += f'<div class="prov">{_esc(dispute)}</div>'
        ledger = i.get("fact_ledger") or {}
        if ledger.get("claims"):
            rows = []
            for unit, claims in list(ledger["claims"].items())[:4]:
                for c in claims[:3]:
                    rows.append(
                        f"{_esc(c.get('source_name'))}: {_esc(c.get('value'))} {_esc(unit)}"
                    )
            if rows:
                extra += '<div class="prov"><strong>Откуда цифры</strong><br>' + "<br>".join(rows) + "</div>"
        return f"""
        <article class="card news-card" tabindex="0" {data_attrs(i)} id="item-{_esc(i['id'])}">
          <div>{badges(i)}<span class="muted">{_esc(i.get('category'))} · {_esc(i.get('source_name'))}</span></div>
          <h3><a href="{_esc(i.get('url') or '#')}" target="_blank" rel="noopener">{_esc(i.get('headline'))}</a></h3>
          <p>{_esc((i.get('summary') or '')[:280])}</p>
          {extra}
          {btns}
        </article>"""

    def event_card(e):
        conf = "".join(
            f'<div class="conflict">{_esc(c.get("detail"))}</div>'
            for c in (e.get("conflicts") or [])
        )
        tl = "".join(
            f"<li><strong>{_esc(t.get('source'))}</strong> · {_esc(str(t.get('at',''))[:16])} — {_esc(t.get('title'))}</li>"
            for t in (e.get("timeline") or [])
        )
        prov = e.get("fact_ledger") or {}
        claims_html = ""
        if prov.get("claims"):
            parts = []
            for unit, claims in list(prov["claims"].items())[:5]:
                for c in claims[:4]:
                    parts.append(
                        f"• {_esc(unit)}={_esc(c.get('value'))} ← {_esc(c.get('source_name'))} "
                        f"(«{_esc((c.get('snippet') or '')[:60])}»)"
                    )
            claims_html = '<div class="prov"><strong>Цифровой след</strong><br>' + "<br>".join(parts) + "</div>"
        badges_e = ""
        if e.get("conflicts"):
            badges_e += '<span class="badge bad">спор</span>'
        if e.get("confirmed"):
            badges_e += '<span class="badge ok">confirmed</span>'
        if e.get("quarantined"):
            badges_e += '<span class="badge warn">карантин</span>'
        search = _esc(((e.get("headline") or "") + " " + " ".join(e.get("sources") or [])).lower())
        return f"""
        <article class="card event-card" data-search="{search}" data-dispute="{'1' if e.get('conflicts') else '0'}">
          <div>{badges_e}<span class="muted">{_esc(e.get('primary_source'))}</span></div>
          <h3>{_esc(e.get('headline'))}</h3>
          <ul class="timeline">{tl}</ul>
          {conf}{claims_html}
        </article>"""

    silent_html = ""
    if silent:
        rows = "".join(
            f"<li><strong>{_esc(s.get('source_name'))}</strong> fail×{_esc(s.get('fail_streak'))}</li>"
            for s in silent[:10]
        )
        silent_html = f"<section><h2>Источники молчат</h2><ul>{rows}</ul></section>"

    diagnostics = state.get("diagnostics") or {}
    source_health = state.get("source_health") or {}
    diag_html = ""
    if not items or diagnostics.get("hint") or source_health:
        sh_rows = "".join(
            (
                "<li><span class='badge "
                + (
                    "ok"
                    if (h or {}).get("status") == "ok"
                    else "bad"
                    if (h or {}).get("status") == "error"
                    else "warn"
                )
                + "'>"
                + _esc((h or {}).get("status"))
                + "</span> <strong>"
                + _esc(name)
                + "</strong> · "
                + _esc((h or {}).get("count", 0))
                + " шт."
                + (
                    (" · " + _esc(((h or {}).get("error") or "")[:120]))
                    if (h or {}).get("error")
                    else ""
                )
                + "</li>"
            )
            for name, h in sorted(source_health.items(), key=lambda x: x[0])[:40]
        )
        hint = diagnostics.get("hint") or (
            "Нажмите «Прогнать пайплайн» — если пусто, смотрите статусы источников ниже."
            if not items else ""
        )
        per = diagnostics.get("collect_per_source") or {}
        per_txt = ", ".join(f"{_esc(k)}={_esc(v)}" for k, v in list(per.items())[:12])
        diag_html = f"""
        <section class="diag">
          <h2>Диагностика прогона</h2>
          <p class="muted">{_esc(hint)}</p>
          <p class="muted">stopped_after={_esc(diagnostics.get('stopped_after') or '—')}
          · items={_esc(diagnostics.get('items', len(items)))}
          {(' · ' + per_txt) if per_txt else ''}</p>
          {"<ul>" + sh_rows + "</ul>" if sh_rows else "<p class='muted'>Нет данных source_health — сделайте новый прогон после деплоя.</p>"}
          <p class="muted">TG/VK без токенов пропускаются. Госпорталы с Railway иногда блокируют IP (403/DNS).</p>
        </section>"""

    audit_html = "".join(
        f"<div><strong>{_esc(a.get('decision') or a.get('action'))}</strong> · "
        f"{_esc(a.get('source_name') or '')} · {_esc(a.get('reason') or a.get('detail') or '')} "
        f"<span class='muted'>{_esc(a.get('decided_at') or a.get('created_at') or '')}</span></div>"
        for a in audit[:25]
    )

    meta = (
        f"{_esc(run_date)[:16]} · в номере {len(in_issue)} · карантин {len(quarantine)} · "
        f"офиц. {_esc(health.get('official_count', '—'))}"
    )
    live_note = "LIVE" if live else "static"

    js = r"""
const state = { filter:'all', focus:0 };
function cards(){
  return [...document.querySelectorAll('.news-card')].filter(c => !c.classList.contains('hidden'));
}
function toast(msg){
  const t=document.getElementById('toast'); t.textContent=msg; t.classList.add('show');
  setTimeout(()=>t.classList.remove('show'), 2600);
}
function applyFilters(){
  const q=(document.getElementById('q').value||'').trim().toLowerCase();
  const cat=document.getElementById('cat').value;
  const filter=state.filter;
  let shown=0;
  document.querySelectorAll('.news-card').forEach(c=>{
    const okQ=!q || (c.dataset.search||'').includes(q);
    const okC=!cat || c.dataset.cat===cat;
    let okF=true;
    if(filter==='issue') okF=c.dataset.status==='issue';
    if(filter==='quarantine') okF=c.dataset.status==='quarantine';
    if(filter==='review') okF=c.dataset.trust==='review';
    if(filter==='verified') okF=c.dataset.trust==='verified';
    if(filter==='dispute') okF=c.dataset.dispute==='1';
    const show=okQ && okC && okF;
    c.classList.toggle('hidden', !show);
    if(show) shown++;
  });
  document.querySelectorAll('.event-card').forEach(c=>{
    const okQ=!q || (c.dataset.search||'').includes(q);
    const okD=filter!=='dispute' || c.dataset.dispute==='1';
    c.classList.toggle('hidden', !(okQ && okD));
  });
  document.getElementById('shown-count').textContent=shown+' карточек';
  focusAt(0);
}
function setFilter(f, btn){
  state.filter=f;
  document.querySelectorAll('.chip').forEach(b=>b.classList.remove('active'));
  if(btn) btn.classList.add('active');
  applyFilters();
}
function focusAt(i){
  const list=cards();
  list.forEach(c=>c.classList.remove('focused'));
  if(!list.length){ state.focus=0; return; }
  state.focus=(i+list.length)%list.length;
  const el=list[state.focus];
  el.classList.add('focused');
  el.focus({preventScroll:false});
  el.scrollIntoView({block:'nearest', behavior:'smooth'});
}
async function decide(id, decision){
  const reason = decision==='reject' ? (prompt('Причина reject (необязательно):')||'') : '';
  const res = await fetch('/api/decide', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({news_id:id, decision, reason})
  });
  const data = await res.json().catch(()=>({}));
  toast(res.ok ? ('OK: '+decision) : ('Ошибка: '+(data.error||res.status)));
  if(res.ok) setTimeout(()=>location.reload(), 450);
}
function decideFocused(decision){
  const list=cards();
  if(!list.length) return;
  decide(list[state.focus].dataset.id, decision);
}
async function runPipeline(){
  toast('Запуск пайплайна...');
  const res = await fetch('/api/run', {method:'POST'});
  const data = await res.json().catch(()=>({}));
  toast(res.ok ? 'Пайплайн принят' : ('Ошибка: '+(data.error||res.status)));
  if(res.ok) setTimeout(()=>location.reload(), 1200);
}
document.getElementById('q').addEventListener('input', applyFilters);
document.getElementById('cat').addEventListener('change', applyFilters);
document.addEventListener('keydown', (e)=>{
  if(e.target && (e.target.tagName==='INPUT' || e.target.tagName==='SELECT' || e.target.tagName==='TEXTAREA')){
    if(e.key==='Escape'){ e.target.blur(); return; }
    return;
  }
  if(e.key==='/' && !e.ctrlKey){ e.preventDefault(); document.getElementById('q').focus(); return; }
  if(e.key==='j' || e.key==='ArrowDown'){ e.preventDefault(); focusAt(state.focus+1); }
  if(e.key==='k' || e.key==='ArrowUp'){ e.preventDefault(); focusAt(state.focus-1); }
  if(e.key==='p' || e.key==='P'){ e.preventDefault(); decideFocused('publish'); }
  if(e.key==='h' || e.key==='H'){ e.preventDefault(); decideFocused('hold'); }
  if(e.key==='r' || e.key==='R'){ e.preventDefault(); decideFocused('reject'); }
  if(e.key==='1') setFilter('all', document.querySelector('[data-f=all]'));
  if(e.key==='2') setFilter('quarantine', document.querySelector('[data-f=quarantine]'));
  if(e.key==='3') setFilter('dispute', document.querySelector('[data-f=dispute]'));
});
applyFilters();
""" if live else "function applyFilters(){}"

    toolbar = ""
    if live:
        toolbar = """
        <div class="toolbar" style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="primary" onclick="runPipeline()">▶ Прогнать</button>
          <a class="btn" href="/api/state" target="_blank">JSON</a>
          <a class="btn" href="/api/audit" target="_blank">Аудит</a>
        </div>"""

    controls = f"""
    <div class="controls">
      <input id="q" type="search" placeholder="Поиск · /" autocomplete="off"/>
      <select id="cat"><option value="">Все рубрики</option>{cat_opts}</select>
      <button class="chip active" data-f="all" onclick="setFilter('all', this)">Все · 1</button>
      <button class="chip" data-f="issue" onclick="setFilter('issue', this)">В номер</button>
      <button class="chip" data-f="quarantine" onclick="setFilter('quarantine', this)">Карантин · 2</button>
      <button class="chip" data-f="review" onclick="setFilter('review', this)">На проверку</button>
      <button class="chip" data-f="verified" onclick="setFilter('verified', this)">Подтверждено</button>
      <button class="chip" data-f="dispute" onclick="setFilter('dispute', this)">Споры · 3</button>
      <span class="count" id="shown-count"></span>
    </div>
    <div class="help">Клавиши: <b>j/k</b> навигация · <b>p</b> publish · <b>h</b> hold · <b>r</b> reject · <b>/</b> поиск · <b>1/2/3</b> фильтры</div>
    """ if live else ""

    return f"""<!DOCTYPE html>
<html lang="ru"><head>
<meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_esc(name)} · доска ({live_note})</title>
<style>{_CSS}</style></head><body>
<header>
  <div class="top">
    <div>
      <h1>{_esc(name)} · fact-desk</h1>
      <div class="meta">{meta} · {_esc(live_note)}</div>
    </div>
    {toolbar}
  </div>
  {controls}
</header>
{diag_html}
<div class="layout">
  <div>
    <section><h2>В номер</h2>
      {''.join(item_card(i) for i in in_issue) or '<p class="muted">Пусто</p>'}
    </section>
    <section><h2>Официальный вестник</h2>
      {''.join(item_card(i, buttons=False) for i in bulletin) or '<p class="muted">Нет</p>'}
    </section>
  </div>
  <div>
    <section><h2>Карантин</h2>
      {''.join(item_card(i) for i in quarantine) or '<p class="muted">Чисто</p>'}
    </section>
    <section><h2>События и споры</h2>
      {''.join(event_card(e) for e in events) or '<p class="muted">Нет</p>'}
    </section>
    {silent_html}
    <section><h2>Аудит решений</h2>
      <div class="audit">{audit_html or '<span class="muted">Пока пусто</span>'}</div>
    </section>
  </div>
</div>
<div class="toast" id="toast"></div>
<script>{js}</script>
</body></html>"""
