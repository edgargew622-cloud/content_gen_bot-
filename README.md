# 🤖 Content-Gen Bot

Самохостинговый Telegram-бот для генерации и публикации контента. Каждый владелец запускает свою копию со своим токеном Telegram, ключами ИИ, каналами и базой данных.

## Features

- **Multi-Provider AI**: DeepSeek → OpenAI → OpenRouter (automatic fallback)
- **4 A/B Formats**: Journalist (А), Explain-like-friend (Б), Fact+Pivot (В), Mini-story (Г)
- **Новости по теме**: поиск свежих материалов по запросу владельца канала
- **Morning/Evening Greetings**: Warm AI-generated messages
- **Multi-Channel**: Independent schedules, topics, and settings per channel
- **Scheduled Queue**: Plan posts for future publication
- **Image Generation**: Hugging Face FLUX / OpenAI gpt-image / Stable Horde — source picked in the bot menu
- **Cross-Posting**: Telegram + Facebook Graph API + TikTok
- **Blog (Telegraph)**: long-form articles with admin approval buttons; teaser to the channel on ✅
- **Web Dashboard**: Analytics, A/B format performance, posting hours
- **Prometheus Metrics**: `/metrics` endpoint for monitoring
- **Admin UI**: Inline keyboard interface with FSM states

## Установка через Docker Compose

Понадобятся Docker с командой `docker compose`, бот от [@BotFather](https://t.me/BotFather) и API-ключ одного из провайдеров: DeepSeek, OpenAI или OpenRouter.

### 1. Скачайте проект и создайте `.env`

[Скачайте ZIP](https://github.com/edgargew622-cloud/content_gen_bot-/archive/refs/heads/main.zip) и распакуйте его. На странице репозитория тот же архив доступен через **Code → Download ZIP**. Откройте терминал в распакованном каталоге.

Если у вас установлен Git, можно скачать проект так:

```sh
git clone https://github.com/edgargew622-cloud/content_gen_bot-.git
cd content_gen_bot-
```

Скрипт создаёт `.env` со случайным паролем PostgreSQL. Если файл уже есть, его можно сразу открыть для редактирования.

Linux и macOS:

```sh
sh setup.sh
```

Windows PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

Откройте `.env` и заполните эти поля.

| Переменная | Что указать |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Токен вашего бота от BotFather |
| `ADMIN_IDS` | Числовые Telegram ID владельцев через запятую. Свой ID можно узнать у `@userinfobot` |
| `TELEGRAM_CHANNEL_ID` | `@username` публичного канала либо числовой ID канала или чата |
| `DEEPSEEK_API_KEY`, `OPENAI_API_KEY` или `OPENROUTER_API_KEY` | Хотя бы один ключ. Оставьте остальные поля пустыми, если провайдеры не нужны |

Модели из примера можно заменить через `DEEPSEEK_MODEL`, `OPENAI_MODEL` и `OPENROUTER_MODEL`. [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/) · [OpenAI](https://developers.openai.com/api/docs/models/gpt-4.1-mini) · [OpenRouter](https://openrouter.ai/openai/gpt-4.1-mini)

### 2. Подключите Telegram

- **Канал.** Назначьте бота администратором с правом публиковать сообщения. Укажите `@username` публичного канала или его числовой ID. Для приватного канала скопируйте ссылку на сообщение вида `https://t.me/c/1234567890/42`. В этом примере ID канала — `-1001234567890`.
- **Группа или супергруппа.** Добавьте бота и разрешите ему отправлять сообщения. Если ID неизвестен, отправьте в группе `/chatid@имя_вашего_бота` от аккаунта из `ADMIN_IDS`. Пока бот ещё остановлен, выполните `docker compose run --rm --no-deps --build bot python -m telegram_setup --find-chat` и скопируйте показанный ID в `.env`.
- **Дополнительные получатели.** Перечислите их в `EXTRA_TARGETS` для копий публикаций или добавьте отдельные профили через меню бота.

При запуске бот проверяет токен и права на основной чат. Для отдельной проверки всех настроенных адресатов выполните `docker compose run --rm --no-deps --build bot python -m telegram_setup`. [Telegram Bot API](https://core.telegram.org/bots/api#getchatmember)

### 3. Запустите бота и проверьте первую публикацию

```sh
docker compose up -d --build --wait --wait-timeout 90
```

Если запуск остановился, посмотрите причину через `docker compose logs --tail 50 bot`.

Откройте личный чат со своим ботом, отправьте `/start` и создайте один пост через меню. Темы можно ввести вручную или сохранить через «Темы → Добавить тему». Например, канал о цветах может использовать «уход за орхидеями», а канал о природе — «бабочки в городских парках». Проверьте предпросмотр и подтвердите отправку. В примере `.env` автоматические публикации выключены. После ручной проверки можно включить `SCHEDULE_HOURS` или `INTERVAL_MINUTES`. Часы расписания указываются в UTC. Без сохранённых тем бот пропускает обычные слоты расписания.

Обычные посты генерируются без поиска новостей. Для разовой новости выберите «Новости по теме» и укажите запрос. Для собственной новостной рубрики в расписании задайте тему с префиксом `news:`, например `WEEKLY_POSTS=sat@13:news:бабочки`. Если поиск ничего подходящего не нашёл, бот пропустит публикацию. Для блога отдельно задайте `BLOG_TOPIC`.

Compose хранит PostgreSQL и настройки бота в отдельных постоянных томах. Для нескольких установок на одном сервере используйте разные имена проектов (`docker compose -p my_bot …`), токены и значения `DASHBOARD_PORT`. Для дашборда задайте `DASHBOARD_TOKEN` и откройте `http://127.0.0.1:8080/` с хоста. В браузере укажите любое имя пользователя и токен как пароль. [Документация Docker Compose](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/)

**Обновление старой Compose-установки.** Сохраните прежнее имя проекта, укажите текущий пароль существующей PostgreSQL в `POSTGRES_PASSWORD` и добавьте `CONTENT_DATA_MOUNT=./data`, чтобы использовать прежний каталог с настройками. У контейнера должны быть права записи в этот каталог.

### Запуск без Docker

Создайте отдельную базу PostgreSQL, задайте `DATABASE_URL` в `.env` и выполните команды в каталоге проекта с Python 3.12.

```sh
python -m pip install -r requirements.txt
python -m telegram_setup
python main.py
```

### Запуск через systemd

Для запуска напрямую под systemd адаптируйте `User`, `WorkingDirectory`, `ExecStart` и `PATH` в `deploy/content-gen-bot.service` под пользователя и каталог установки. Затем установите unit, чтобы бот стартовал после перезагрузки:

```bash
sudo install -D -m 0644 deploy/content-gen-bot.service /etc/systemd/system/content-gen-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now content-gen-bot
sudo systemctl status content-gen-bot
```

View logs with `journalctl -u content-gen-bot -f`.

Optional timers (same install steps, then `systemctl enable --now <name>.timer`):

- `content-gen-bot-backup` — daily DB + `data/` + `.env` backup to `/var/backups/content-gen-bot`, kept 14 days. Restore: [deploy/restore.md](deploy/restore.md)
- `content-gen-bot-healthcheck` — every 5 min; Telegram alert to `ADMIN_IDS` if the bot is down, the scheduler stopped, no posts for 13 h, or systemd restarted it

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `TELEGRAM_BOT_TOKEN` | Bot token from @BotFather | ✅ |
| `TELEGRAM_CHANNEL_ID` | Primary channel or chat (`@my_channel` or numeric ID) | ✅ |
| `ADMIN_IDS` | Comma-separated admin user IDs | ✅ |
| `DEEPSEEK_API_KEY` | DeepSeek API key (primary) | one of three ✅ |
| `DEEPSEEK_MODEL` | Default: `deepseek-flash` | |
| `OPENAI_API_KEY` | OpenAI API key (fallback #1, voice via Whisper) | one of three ✅ |
| `OPENAI_MODEL` | `.env.example` uses `gpt-4.1-mini` | |
| `OPENROUTER_API_KEY` | OpenRouter API key (fallback #2) | one of three ✅ |
| `OPENROUTER_MODEL` | Default: `openai/gpt-4.1-mini` | |
| `POSTGRES_PASSWORD` | Password for the bundled PostgreSQL instance | With Compose |
| `DATABASE_URL` | PostgreSQL connection string | Without Compose |
| `SCHEDULE_HOURS` | Comma-separated UTC hours | |
| `INTERVAL_MINUTES` | Alternative: post every N minutes | |
| `MORNING_HOUR` | UTC hour for morning greeting | |
| `EVENING_HOUR` | UTC hour for evening greeting | |
| `DASHBOARD_URL` | Public URL for dashboard link | |
| `DASHBOARD_TOKEN` | Enables and protects the dashboard | For dashboard |
| `DASHBOARD_PORT` | Host port for the Compose dashboard, defaults to `8080` | |
| `FB_PAGE_ID` | Facebook page ID | |
| `FB_USER_TOKEN` | Facebook user token | |
| `TIKTOK_ENABLED` | Enable TikTok publishing | |

## Обновление ключа Facebook и восстановление профилей

- Для ротации укажите новый `ENCRYPTION_KEY` и добавьте старый в `ENCRYPTION_PREVIOUS_KEYS`. После успешного чтения бот обновит сохранённый токен. Убирайте старый ключ из рабочего окружения только после проверки. Для старых резервных копий может потребоваться соответствующий прежний ключ.
- Токен Facebook из действующей установки читается в прежнем формате. Для новой записи нужен ключ. При ошибке расшифровки бот может взять токен из `FB_PAGE_ACCESS_TOKEN`, если он настроен. Чтобы вернуться к версии бота до этого обновления, понадобится совместимая резервная копия токена.
- При повреждении всего `channels.json` запуск останавливается с сообщением о файле. Восстановите файл из копии или исправьте JSON. Когда повреждён один профиль, остальные загружаются, а исходная проблемная запись остаётся в файле.

## Commands

| Command | Description |
|---------|-------------|
| `/start` | Initialize bot session |
| `/menu` | Show main menu |
| `/chatid` | Show the current chat ID to configured administrators |
| `/export` | Export post history as CSV |

## Development

```bash
# Install dev dependencies
pip install -r requirements.txt

# Run tests
make test

# Lint & format
make lint
make format

# Build Docker image
make docker-build

# Run with Docker Compose
make docker-up
```

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for detailed component diagram and design decisions.

## License

MIT
