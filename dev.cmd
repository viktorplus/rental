@echo off
rem Debug mode in Docker: MySQL and runserver with the code of this folder (docker\docker-compose.dev.yml). Ctrl+C closes the
rem log, the containers go on; back to the usual mode: docker compose up -d web. Stop: docker compose stop.
setlocal
cd /d "%~dp0"
set "FILES=-f docker-compose.yml -f docker/docker-compose.dev.yml"
docker compose %FILES% up -d --build --wait web
if errorlevel 1 (
  docker compose %FILES% logs --tail 30 web
  pause
  exit /b 1
)
echo The site answers at:
docker compose %FILES% port web 8000
docker compose %FILES% logs --tail 5 -f web
