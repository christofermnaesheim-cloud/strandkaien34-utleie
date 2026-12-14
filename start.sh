#!/bin/sh
# Oppstart på Railway: migrer databasen, legg inn standardoppsett, samle statiske filer og start webserveren.
set -e
python manage.py migrate --noinput
python manage.py oppsett
python manage.py collectstatic --noinput
exec gunicorn s34.wsgi --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-2} --timeout 60 --access-logfile -
