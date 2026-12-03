#!/bin/sh
# Runs manage.py on SQLite: only this process gets MYSQL=False, the .env file is not changed.
MYSQL=False python manage.py "$@"
