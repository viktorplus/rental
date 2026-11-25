
# Rental — аренда жилья

Backend приложения для аренды жилья: объявления, поиск, бронирование, отзывы.
Django 6.1, Django REST Framework, MySQL 8.4.

## Запуск на локальной машине

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # macOS / Linux

pip install -r requirements.txt

cp .env.example .env              # впишите свой SECRET_KEY (команда — в .env.example)

python manage.py runserver
```

API: http://127.0.0.1:8000/api/v1/

## MySQL в Docker

```bash
docker compose up -d db           # контейнер с MySQL, порт DB_PORT из .env
# в .env: MYSQL=True
python manage.py migrate
docker compose stop db
```