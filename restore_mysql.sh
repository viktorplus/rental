#!/bin/sh
# Loads a copy made by backup_mysql.sh into the database of the db container: ./restore_mysql.sh <file>.
# The file is always named: a restore replaces the data, so no default copy is taken by mistake.
# Each table of the copy replaces the table of the same name; stop web first (docker compose stop web) so that
# nobody writes in between. The password stays in the container, as in the copy.
set -e
if [ -z "$1" ]; then
  echo "Name the copy to load: ./restore_mysql.sh backups/mysql.sql" >&2
  exit 1
fi
file="$1"
if [ ! -f "$file" ]; then
  echo "No such file: $file" >&2
  exit 1
fi
docker compose exec -T db sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -u root "$MYSQL_DATABASE"' < "$file"
echo "Restored: $file"
