# Восстановление из бэкапа

Бэкапы: `/var/backups/content-gen-bot/` (ежедневно в 03:00, хранятся 14 дней).
Ручной запуск: `systemctl start content-gen-bot-backup`.

- `db_YYYYMMDD_HHMMSS.dump` — база PostgreSQL (pg_dump custom-формат)
- `files_YYYYMMDD_HHMMSS.tar.gz` — `data/` (каналы, темы, FSM) и `.env`

## База

```bash
systemctl stop content-gen-bot
su postgres -c "dropdb content_gen_bot && createdb -O content_bot content_gen_bot"
pg_restore --no-owner -h 127.0.0.1 -U content_bot -d content_gen_bot \
    /var/backups/content-gen-bot/db_YYYYMMDD_HHMMSS.dump
systemctl start content-gen-bot
```

## Файлы

```bash
systemctl stop content-gen-bot
tar -xzf /var/backups/content-gen-bot/files_YYYYMMDD_HHMMSS.tar.gz -C /root/content_gen_bot
systemctl start content-gen-bot
```
