#!/bin/sh
set -eu
umask 077
dest=${1:?Usage: sh deploy/backup.sh /private/backup-directory}
mkdir -p "$dest"
file="$dest/zfxx-$(date -u +%Y%m%dT%H%M%SZ).dump"
test ! -e "$file"
tmp=$(mktemp "$dest/.zfxx.XXXXXX")
trap 'rm -f "$tmp"' EXIT
docker compose exec -T db pg_dump -Fc -U postgres -d zfxx > "$tmp"
docker compose exec -T db pg_restore -l < "$tmp" > /dev/null
mv "$tmp" "$file"
echo "$file"
