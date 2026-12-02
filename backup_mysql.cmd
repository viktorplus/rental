@echo off
rem Copies the MySQL database of the db container into a file: backup_mysql.cmd [file], backups\mysql.sql by default.
rem The password stays in the container, as in backup_mysql.sh.
setlocal
set "FILE=%~1"
if "%FILE%"=="" set "FILE=backups\mysql.sql"
for %%F in ("%FILE%") do if not exist "%%~dpF" mkdir "%%~dpF"
docker compose exec -T db sh -c "MYSQL_PWD=\"$MYSQL_ROOT_PASSWORD\" exec mysqldump -u root --single-transaction --routines \"$MYSQL_DATABASE\"" > "%FILE%.part"
if errorlevel 1 (
  del "%FILE%.part"
  exit /b 1
)
move /y "%FILE%.part" "%FILE%" >nul
echo Saved: %FILE%
