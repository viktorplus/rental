#!/bin/sh
# Runs manage.py on MySQL: only this process gets MYSQL=True, the .env file is not changed.
MYSQL=True python manage.py "$@"
