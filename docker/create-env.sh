#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ -e .env ]; then
  echo ".env already exists" >&2
  exit 1
fi
umask 077
while IFS= read -r line; do
  case "$line" in
    '#'*) ;;
    *=) line="$line$(openssl rand -hex 32)" ;;
  esac
  printf '%s\n' "$line"
done < .env.example > .env
echo "Created .env"
