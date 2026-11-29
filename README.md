# Rental — аренда жилья

Backend приложения для аренды жилья на Django REST Framework.

## Стек

Python 3.14, Django 6.1, Django REST Framework, drf-spectacular (Swagger), MySQL 8.4 в Docker, SQLite для
разработки, django-environ (`.env`), Faker (демо-данные), ruff.

## Запуск

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # macOS / Linux

pip install -r requirements-dev.txt
cp .env.example .env              # впишите SECRET_KEY и SEED_USER_PASSWORD

python manage.py migrate
python manage.py seed             # демо-данные
python manage.py createsuperuser
python manage.py runserver
```

Админка — http://127.0.0.1:8000/admin/, Swagger — http://127.0.0.1:8000/api/v1/docs/.

## MySQL

В `.env` всегда `MYSQL=False` (SQLite). Команды на MySQL запускает помощник `manage_mysql`; перед первым запуском
впишите в `.env` пароли `DB_PASSWORD` и `DB_ROOT_PASSWORD`.

```bash
docker compose up -d --wait db
.\manage_mysql.cmd migrate        # PowerShell, cmd
./manage_mysql.sh migrate         # Git Bash, macOS, Linux
```

## Демо-данные

`python manage.py seed` создаёт земли, города, пользователей, объявления, брони, отзывы и историю. Пароль всех
демо-пользователей — `SEED_USER_PASSWORD` из `.env`. Арендодатели — `landlord1@example.com` ... `landlord6@example.com`,
арендаторы — `tenant1@example.com` ... `tenant12@example.com`.

## API

Все адреса начинаются с `/api/v1/`.

| Адрес | Методы | Кто |
|---|---|---|
| `health/` | GET | все |
| `locations/lands/`, `locations/cities/?land=` | GET | все |
| `listings/` | GET (страницы: `page`, `page_size`) | все |
| `listings/{pk}/` | GET | все |
| `schema/`, `docs/`, `schema/redoc/` | GET | все |

## Тесты и проверка кода

```bash
python manage.py test                     # SQLite
.\manage_mysql.cmd test --noinput         # MySQL: PowerShell, cmd
./manage_mysql.sh test --noinput          # MySQL: Git Bash, macOS, Linux
ruff check .
```
