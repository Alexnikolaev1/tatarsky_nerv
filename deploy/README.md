# Доставка «Татарский Нерв» для редакции (Windows)

## Быстрый старт

```powershell
# из корня проекта
powershell -ExecutionPolicy Bypass -File deploy\install.ps1

# от администратора — автопрогон и автодоска
powershell -ExecutionPolicy Bypass -File deploy\register_tasks.ps1

# или без Планировщика:
deploy\start_all.bat
```

- Доска: http://127.0.0.1:8787/
- Остановка: `deploy\stop_all.bat`
- Снять задачи: `deploy\unregister_tasks.ps1`

## Что ставится

| Компонент | Назначение |
|-----------|------------|
| `venv` + deps | изолированное окружение |
| Ярлыки на рабочем столе | Доска / Прогон / Старт сервисов |
| Task Scheduler | 07:30 и 18:00 прогон + доска при входе |

## Переменные окружения (опционально)

- `TG_API_ID`, `TG_API_HASH`, `VK_TOKEN` — живые соцсети
- `OPENAI_API_KEY` + `llm.enabled: true` — LLM-карантин
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` + `digest.enabled: true` — дайджест

## Проверка

```bash
python -m unittest discover -s tests -v
python main.py --dry-run --print-stats
```

Облачный деплой: [railway/README.md](railway/README.md).
