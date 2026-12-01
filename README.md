# Rental — аренда жилья

Backend приложения для аренды жилья на Django REST Framework.

## Стек

Python 3.14, Django 6.1, Django REST Framework, drf-spectacular (Swagger), вход по JWT (djangorestframework-simplejwt),
фильтры каталога (django-filter), MySQL 8.4 в Docker, SQLite для разработки, django-environ (`.env`), Faker (демо-данные),
ruff.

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
| `listings/` | GET (поиск, фильтры, сортировка, страницы: `page`, `page_size`) | все |
| `listings/` | POST | арендодатель |
| `listings/my/` | GET | арендодатель (свои объявления) |
| `listings/{pk}/` | GET | все |
| `listings/{pk}/` | PATCH, DELETE | владелец объявления |
| `auth/register/` | POST | все |
| `auth/login/`, `auth/refresh/`, `auth/logout/` | POST | все |
| `auth/me/` | GET, PATCH | вошедший |
| `auth/become-landlord/` | POST | арендатор |
| `schema/`, `docs/`, `schema/redoc/` | GET | все |

### Объявления арендодателя

`POST listings/` создаёт объявление с вложенным адресом: известный адрес берётся из базы, новый создаётся. На
одном адресе — одно живое объявление, второе получает 409 `address_taken`. `PATCH listings/{pk}/` правит своё
объявление (`is_active: false` скрывает его из каталога), `DELETE` — мягкое удаление, ответ 204; восстанавливает
администратор в админке. Скрытое или ещё не проверенное объявление владелец видит по `listings/{pk}/` и в
`listings/my/`; остальным оно отвечает 404 `listing_not_found`. Чужое публичное объявление править нельзя — 403.

### Поиск, фильтры, сортировка

| Параметр `listings/` | Что делает |
|---|---|
| `price_min`, `price_max` | цена ночи от и до, включительно |
| `rooms_min`, `rooms_max` | комнат от и до, включительно |
| `housing_type` | тип жилья: `apartment`, `house`, `studio`, `room` |
| `location` | часть названия города, района или земли, без учёта регистра |
| `search` | слова в заголовке или описании, без учёта регистра |
| `ordering` | `price`, `created_at` (с минусом — по убыванию); без параметра — новые сверху |

Параметры складываются: `?location=berlin&price_max=100&ordering=price`; пустой параметр не применяется. Неверное
значение — 400 `invalid` с ошибкой в `fields` под именем параметра: не число в `price_min`, неизвестный
`housing_type`, неизвестное поле в `ordering`, `price_min` больше `price_max`. `listings/my/` фильтры не применяет.

### Вход

`auth/login/` по email и паролю отдаёт токены `access` и `refresh` в теле ответа. Запрос с входом — заголовок
`Authorization: Bearer <access>` (в Swagger — кнопка Authorize). `auth/refresh/` выдаёт новую пару,
`auth/logout/` отправляет `refresh` в чёрный список; оба берут `refresh` из тела запроса. Регистрация отвечает
202 одинаково для свободного и занятого email.

## Тесты и проверка кода

```bash
python manage.py test                     # SQLite
.\manage_mysql.cmd test --noinput         # MySQL: PowerShell, cmd
./manage_mysql.sh test --noinput          # MySQL: Git Bash, macOS, Linux
ruff check .
```
