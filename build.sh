#!/usr/bin/env bash
set -o errexit

python -m pip install --upgrade pip
pip install -r requirements.txt

python manage.py collectstatic --noinput
python manage.py migrate --noinput

# Seed initial demo catalog automatically only on a fresh/empty database
python -c "
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()
from django.core.management import call_command
from store.models import Category
if Category.objects.count() == 0:
    print('Empty database detected — seeding initial catalog...')
    call_command('seed_store')
else:
    print('Database already seeded; skipping seed_store.')
"
