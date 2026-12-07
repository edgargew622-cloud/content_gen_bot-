#!/bin/sh
set -eu
cd "$(dirname "$0")"

if [ -e .env ] || [ -L .env ]; then
    printf '%s\n' '.env already exists. Edit it to configure the bot.'
    exit 0
fi

password=$(od -An -N 24 -tx1 /dev/urandom | tr -d '[:space:]')
if [ "${#password}" -ne 48 ]; then
    printf '%s\n' 'Could not generate the PostgreSQL password.' >&2
    exit 1
fi

umask 077
set -C
sed "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=$password/" .env.example > .env
printf '%s\n' 'Created .env. Set your Telegram token, admin ID, target chat and AI key.'
