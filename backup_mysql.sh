#!/bin/sh
# Copies the MySQL database of the db container into a file: ./backup_mysql.sh [file], backups/mysql.sql by default.
# The password stays in the container: mysqldump gets it from MYSQL_PWD set inside the container from its own
# MYSQL_ROOT_PASSWORD, so it is neither printed nor written in a command line of this computer.
set -e
file="${1:-backups/mysql.sql}"
mkdir -p "$(dirname "$file")"
# The copy goes to a .part file first: a failed run does not leave a broken copy under the real name.
docker compose exec -T db sh -c \
  'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysqldump -u root --single-transaction --routines "$MYSQL_DATABASE"' \
  > "$file.part" || { rm -f "$file.part"; exit 1; }
mv "$file.part" "$file"
echo "Saved: $file"
