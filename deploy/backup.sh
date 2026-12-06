#!/usr/bin/env bash
# Ежедневный бэкап Content-Gen Bot: база PostgreSQL + data/ + .env.
# Запускается systemd-таймером content-gen-bot-backup.timer.
# Восстановление: см. deploy/restore.md
set -euo pipefail

APP_DIR="${APP_DIR:-/root/content_gen_bot}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/content-gen-bot}"
KEEP_DAYS="${KEEP_DAYS:-14}"

umask 077
mkdir -p "$BACKUP_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"

# DATABASE_URL берём из .env (без source: в .env есть значения с пробелами)
db_url="$(grep -E '^DATABASE_URL=' "$APP_DIR/.env" | head -1 | cut -d= -f2-)"
if [[ -z "$db_url" ]]; then
    echo "DATABASE_URL не найден в $APP_DIR/.env" >&2
    exit 1
fi

db_file="$BACKUP_DIR/db_$stamp.dump"
files_file="$BACKUP_DIR/files_$stamp.tar.gz"

# custom-формат: сжат, восстанавливается выборочно через pg_restore
pg_dump --format=custom --no-owner --dbname="$db_url" --file="$db_file.tmp"
pg_restore --list "$db_file.tmp" >/dev/null  # дамп читается -- иначе не сохраняем
mv "$db_file.tmp" "$db_file"

tar -czf "$files_file.tmp" -C "$APP_DIR" data .env
mv "$files_file.tmp" "$files_file"

find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'db_*.dump' -o -name 'files_*.tar.gz' \) \
    -mtime +"$KEEP_DAYS" -delete

echo "Backup OK: $(du -h "$db_file" | cut -f1) db, $(du -h "$files_file" | cut -f1) files -> $BACKUP_DIR"
