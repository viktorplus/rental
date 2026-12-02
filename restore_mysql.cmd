@echo off
rem Loads a copy made by backup_mysql.cmd into the database of the db container: restore_mysql.cmd <file>.
rem The file is always named: a restore replaces the data. Stop web first: docker compose stop web.
setlocal
set "FILE=%~1"
if "%FILE%"=="" (
  echo Name the copy to load: restore_mysql.cmd backups\mysql.sql 1>&2
  exit /b 1
)
if not exist "%FILE%" (
  echo No such file: %FILE% 1>&2
  exit /b 1
)
docker compose exec -T db sh -c "MYSQL_PWD=\"$MYSQL_ROOT_PASSWORD\" exec mysql -u root \"$MYSQL_DATABASE\"" < "%FILE%"
if errorlevel 1 exit /b 1
echo Restored: %FILE%
