# Railway — Татарский Нерв

Прод-доска редактора в облаке: HTTP + Volume + Basic Auth + cron прогон.

## Архитектура

```
┌─────────────────┐     Volume /data      ┌──────────────────┐
│  Service: web   │◄──── sqlite, DOCX ────┤ Cron: worker     │
│  board_server   │     board_state.json  │ scheduler --once │
│  :$PORT         │                       │ 0 30 0,11 * *    │
└─────────────────┘                       └──────────────────┘
```

**Минимальный вариант (один сервис):** только `web` + `SCHEDULE_INLINE=1`
(прогоны 07:30 / 18:00 Asia/Novosibirsk внутри того же контейнера).

## 1. Создать проект

1. [railway.app](https://railway.app) → New Project → Deploy from GitHub (этот репо).
2. Builder подхватит `Dockerfile` + `railway.toml`.
3. Add Volume → mount path **`/data`** (обязательно).
4. Generate Domain на web-сервисе.

## 2. Variables (web)

| Variable | Значение |
|----------|----------|
| `BOARD_PASSWORD` | сильный пароль (**обязателен**) |
| `BOARD_USER` | `editor` (логин Basic Auth) |
| `NERV_HOME` | `/data` |
| `NERV_ENV` | `production` |
| `SCHEDULE_INLINE` | `1` (если без отдельного cron) |
| `SCHEDULE_TIMES` | `07:30,18:00` |
| `TG_API_ID` / `TG_API_HASH` | опционально, live Telegram |
| `VK_TOKEN` | опционально |
| `OPENAI_API_KEY` | если `llm.enabled` в config |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | дайджест |

Start command (по умолчанию из Dockerfile):

```bash
python deploy/railway/start_web.py
```

Healthcheck: **`/healthz`** (без авторизации).

## 3. Отдельный Cron Worker (рекомендуется)

1. New Service → same repo / same Dockerfile.
2. Start command:

```bash
python deploy/railway/start_worker.py
```

3. В настройках сервиса: **Cron Schedule**  
   - Утро НСК (UTC+7): `30 0 * * *` → 07:30  
   - Вечер: `0 11 * * *` → 18:00  

4. Тот же Volume `/data` и те же env (кроме `BOARD_*` — worker их не слушает).

На worker **не** нужен публичный домен.

## 4. Вход на доску

Откройте `https://<your-app>.up.railway.app/` → браузер спросит логин/пароль  
(`BOARD_USER` / `BOARD_PASSWORD`).

API альтернатива:

```bash
curl -H "X-Board-Token: $BOARD_TOKEN" https://.../api/state
```

## Если доска пустая

1. Нажмите **Прогнать пайплайн** и подождите 1–2 минуты (не перезапускайте сервис сразу).
2. На доске появится блок **Диагностика прогона** со статусами источников.
3. Без `TG_API_ID` / `TG_API_HASH` / `VK_TOKEN` соцсети пропускаются — это нормально.
4. Рабочие официальные источники с облака: МЧС 54, МВД НСО, nso.ru/news, chany/ust-tarka, НГС, ВН.ру.
5. `tatarsk.nso.ru` и `omskportal.ru` по умолчанию выключены (DNS/403 с Railway).

## 5. Проверка

```bash
curl -fsS https://<app>/healthz
# {"ok":true,"service":"tatarsky-nerv",...}
```

После первого прогона (кнопка Run на доске или cron) — карточки в UI, файлы в `/data/output`.

## 6. Локальная имитация Railway

```bash
mkdir -p .railway-data
set NERV_HOME=%CD%\.railway-data
set NERV_ENV=production
set BOARD_PASSWORD=devpass
set PORT=8080
set HOST=0.0.0.0
set SCHEDULE_INLINE=0
python board_server.py --no-open
```

## Замечания

- SQLite на Volume — нормально для одного writer (web decide + редкий cron).
- Telethon session храните в Volume (`NERV_HOME`) или отключите TG до ручной авторизации.
- Без `BOARD_PASSWORD` / `BOARD_TOKEN` контейнер **не стартует** (публичный bind).
- Windows-доставка редакции по-прежнему в `deploy/` (Task Scheduler).
