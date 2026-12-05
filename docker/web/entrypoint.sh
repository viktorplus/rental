#!/bin/sh
# Start of the web container: migrations first (the database is already healthy: depends_on in docker-compose.yml),
# then gunicorn. set -e: failed migrations stop the container instead of serving an old database schema.
set -e

python manage.py migrate --noinput

# Requests served at the same time by the one gunicorn process, each in its own thread.
threads=4

# gunicorn is a production server (runserver is for development only).
#   --workers 1: one process. The limits of login and registration (the scopes login and register of
#     DEFAULT_THROTTLE_RATES) are counted in the memory of the process: two processes would keep two counters
#     and let twice as many attempts through. The threads of one process share one counter.
#   --worker-class gthread --threads: a request that waits (Nominatim after a new address, a slow upload of a photo)
#     takes one thread, the other requests go on in the other threads instead of waiting for it.
#   --keep-alive 125: an idle connection stays open longer than in Caddy (120 seconds). Otherwise Caddy may send a
#     request into a connection that gunicorn is closing at that moment, and the visitor gets 502.
#   --access-logfile -: a line for every request goes to stdout, docker compose logs web shows it.
# exec: gunicorn takes the place of sh and gets the stop signal of docker compose stop directly.
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 1 --worker-class gthread --threads "$threads" \
    --keep-alive 125 --access-logfile -
