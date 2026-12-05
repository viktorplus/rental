# Rental — аренда жилья

Приложение для аренды жилья: API на Django REST Framework и сайт на React — объявления, поиск, брони, отзывы.

| Раздел | Что внутри |
|---|---|
| [Запуск](#запуск) | установка, настройки `.env`, демо-данные, команды |
| [API](#api) | адреса, права, правила и коды ответов |
| [Сайт](#сайт) | клиент на React |
| [Тесты и проверка кода](#тесты-и-проверка-кода) | как запустить проверки |
| [Docker](#docker) | приложение в контейнерах, копия базы |
| [Сервер](#сервер) | выкладка, автообновление, домен |
| [Перед сдачей](#перед-сдачей) | последние проверки |

## Стек

| Часть | Технологии |
|---|---|
| API | Python 3.14, Django 6.1, Django REST Framework, django-filter |
| Вход | JWT (djangorestframework-simplejwt) |
| Документация | drf-spectacular: Swagger и ReDoc |
| База | MySQL 8.4 в Docker, запасная — SQLite |
| Карта и координаты | Nominatim, © OpenStreetMap contributors, ODbL |
| Сайт | React, Vite |
| Переводы и оценки | Gemini, Babel |
| Сервер | Docker, gunicorn, WhiteNoise, Caddy |

## Запуск

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # macOS / Linux

pip install -r requirements-dev.txt
cp .env.example .env              # впишите SECRET_KEY, DB_PASSWORD, DB_ROOT_PASSWORD и SEED_USER_PASSWORD

docker compose up -d --wait db    # MySQL в контейнере
python manage.py migrate
python manage.py seed             # демо-данные
python manage.py createsuperuser
python manage.py runserver
```

| Что открыть | Адрес |
|---|---|
| Swagger | http://127.0.0.1:8000/api/v1/docs/ |
| Админка | http://127.0.0.1:8000/admin/ |

### Демо-пользователи

Пароль у всех один — `SEED_USER_PASSWORD` из `.env`.

| Роль | Email |
|---|---|
| Арендодатель | `l1@x.xx` … `l6@x.xx`; `l1` и `l2` ещё и арендаторы |
| Арендатор | `t1@x.xx` … `t12@x.xx` |

### Настройки в `.env`

Обязательные — четыре переменные из команды выше. Остальные включают дополнительные возможности:

| Переменная | Что даёт | Если пусто |
|---|---|---|
| `NOMINATIM_USER_AGENT` | координаты адресов и карта | адреса сохраняются без координат |
| `GEMINI_API_KEY` | переводы объявлений и ИИ-рейтинг | новые переводы и оценки не создаются |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` | письма о бронях | письма печатаются в консоль |

### Команды `manage.py`

| Команда | Что делает | На сервере |
|---|---|---|
| `seed` | создаёт демо-данные | один раз, на пустой базе |
| `seed --clear` | стирает данные и создаёт заново; только при `DEBUG=True` | запрещена |
| `complete_bookings` | завершает прошедшие брони, закрывает заявки без ответа | каждый час |
| `translate_listings` | переводит объявления на английский и немецкий | каждый час |
| `rate_listings` | считает ИИ-рейтинг по отзывам | раз в сутки |
| `geocode_addresses` | ищет координаты адресов, у которых их нет | раз в сутки |
| `flushexpiredtokens` | удаляет просроченные токены входа | раз в сутки |

### SQLite вместо MySQL

Docker не нужен. Любая команда `manage.py` запускается через помощник, `.env` не меняется:

```bash
.\manage_sqlite.cmd migrate       # PowerShell, cmd
./manage_sqlite.sh migrate        # Git Bash, macOS, Linux
```

## API

Все адреса начинаются с `/api/v1/`. Поля запросов и ответов — в Swagger.

| Адрес | Методы | Что делает |
|---|---|---|
| `health/` | GET | работает ли сервер и база |
| `auth/register/` | POST | регистрация |
| `auth/login/`, `auth/refresh/`, `auth/logout/` | POST | вход, новая пара токенов, выход |
| `auth/me/` | GET, PATCH | свой профиль; `is_landlord` — арендодатель ли вы |
| `auth/become-landlord/` | POST | стать арендодателем |
| `locations/lands/`, `locations/cities/?land=` | GET | земли и города |
| `listings/` | GET, POST | каталог с поиском; новое объявление |
| `listings/my/` | GET | свои объявления |
| `listings/{pk}/` | GET, PATCH, DELETE | карточка объявления |
| `listings/{pk}/reviews/` | GET | отзывы об объявлении |
| `listings/{pk}/photos/` | POST | добавить фото |
| `listings/{pk}/photos/{photo_pk}/` | DELETE | удалить фото |
| `listings/{pk}/translations/` | GET | переводы объявления |
| `listings/{pk}/translations/{language}/` | PUT, DELETE | свой перевод |
| `bookings/` | GET, POST | свои брони, `can_review` — можно ли оставить отзыв; новая заявка |
| `bookings/incoming/` | GET | брони своих объявлений, `?listing=` — одного из них |
| `bookings/{pk}/` | GET | карточка брони |
| `bookings/{pk}/confirm/`, `bookings/{pk}/reject/`, `bookings/{pk}/cancel/` | POST | подтвердить, отклонить, отменить |
| `reviews/` | POST | новый отзыв |
| `reviews/{pk}/` | PATCH, DELETE | исправить или удалить отзыв |
| `activity/popular-searches/`, `activity/popular-listings/` | GET | популярные запросы и объявления |
| `schema/`, `docs/`, `schema/redoc/` | GET | схема OpenAPI, Swagger, ReDoc |

### Роли

| Кто | Что может | Как получить роль |
|---|---|---|
| Гость | искать жильё, читать карточки и отзывы | вход не нужен |
| Арендатор | бронировать, писать отзывы | регистрация |
| Арендодатель | вести объявления, отвечать на заявки | при регистрации или `auth/become-landlord/` |
| Модератор | подтверждать арендодателей, удалять отзывы | группа `moderator`, работа в админке |
| Администратор | управлять данными в админке | `createsuperuser` |

Объявления видны в каталоге, когда модератор подтвердил арендодателя.

### Вход

1. `auth/login/` принимает email и пароль и отдаёт токены `access` и `refresh`.
2. С каждым запросом уходит заголовок `Authorization: Bearer <access>`; в Swagger — кнопка Authorize.
3. Когда `access` истёк, `auth/refresh/` выдаёт новую пару.

### Ошибки

Любая ошибка — JSON с одинаковыми полями:

| Поле | Что в нём |
|---|---|
| `detail` | текст для человека на языке запроса |
| `code` | код для программы, от языка не зависит |
| `fields` | ошибки по полям, только у ответа 400 `invalid` |

### Язык ответа

Язык выбирает заголовок `Accept-Language`: `ru`, `en` или `de`. Без него ответ на английском.

### Поиск и фильтры

| Параметр `listings/` | Что делает |
|---|---|
| `price_min`, `price_max` | цена ночи от и до |
| `rooms_min`, `rooms_max` | комнат от и до |
| `guests` | принимает столько гостей или больше |
| `housing_type` | тип жилья: `apartment`, `house`, `studio`, `room` |
| `city` | `id` города из `locations/cities/` |
| `location` | часть названия города, района или земли |
| `search` | слова в заголовке или описании на любом языке |
| `available_from`, `available_to` | свободно на эти даты (`2027-01-10`), только вместе |
| `ordering` | `price`, `created_at`, `reviews_count`, `views_count`; с минусом — по убыванию |
| `page`, `page_size` | страница и её размер |

Параметры складываются: `listings/?location=berlin&price_max=100&ordering=price`.

### Правила объявлений

| Что проверяется | Ответ |
|---|---|
| на этом адресе уже есть объявление | 409 `address_taken` |
| удаление, когда впереди есть брони | 409 `listing_has_bookings` |
| скрытое или неподтверждённое объявление открывает не владелец | 404 `listing_not_found` |
| фото: не картинка, слишком большое или их уже слишком много | 400 `invalid` |

### Правила броней

| Что проверяется | Ответ |
|---|---|
| заезд в прошлом, выезд не позже заезда, слишком много ночей или гостей | 400 `invalid` |
| бронь своего объявления | 403 `own_listing` |
| слишком много заявок ждут ответа | 409 `pending_limit_reached` |
| даты заняты | 409 `dates_unavailable` |
| чужая бронь | 403 `not_your_booking` |

Статусы брони:

| Статус | Что значит | Что может быть дальше |
|---|---|---|
| `pending` | заявка ждёт ответа | `confirmed`, `rejected`, `cancelled`, `expired` |
| `confirmed` | подтверждена | `cancelled`, `completed` |
| `rejected` | отклонена арендодателем | — |
| `cancelled` | отменена | — |
| `expired` | ответа не было, день заезда прошёл | — |
| `completed` | проживание закончилось | — |

Кто меняет статус:

| Действие | Кто | Когда |
|---|---|---|
| `confirm` | арендодатель | заявка ждёт ответа, день заезда не прошёл |
| `reject` | арендодатель | заявка ждёт ответа |
| `cancel` | арендатор | заявка или подтверждённая бронь, не позже срока отмены |
| `cancel` | арендодатель | подтверждённая бронь до дня заезда, причина обязательна |

О новой заявке, ответе на неё и отмене вторая сторона получает письмо.

### Правила отзывов

| Что проверяется | Ответ |
|---|---|
| чужая бронь | 403 `not_your_booking` |
| проживание ещё не закончилось | 409 `review_not_allowed` |
| срок для отзыва прошёл | 409 `review_window_closed` |
| отзыв об этой брони удалил модератор | 409 `review_removed` |
| отзыв уже есть | 409 `review_exists` |
| вторая правка | 409 `review_edit_not_allowed` |
| второе удаление | 409 `review_delete_not_allowed` |

### Лимиты

Числа правил хранятся в константах, менять их нужно там.

| Константа | Что ограничивает | Файл |
|---|---|---|
| `MAX_NIGHTS`, `MAX_DAYS_AHEAD` | длина брони и как далеко вперёд | `apps/bookings/constants/` |
| `MAX_PENDING_BOOKINGS` | заявок без ответа у арендатора | `apps/bookings/constants/` |
| `CANCELLATION_DEADLINE_DAYS` | срок отмены до заезда | `apps/bookings/constants/` |
| `REVIEW_WINDOW_DAYS` | дней на отзыв после выезда | `apps/reviews/constants/` |
| `MAX_GUESTS`, `MAX_ROOMS` | гостей и комнат в объявлении | `apps/listings/constants/` |
| `MAX_PHOTOS`, `MAX_PHOTO_SIZE_MB`, `MAX_PHOTO_PIXELS` | число и размер фото | `apps/listings/constants/` |
| `DEFAULT_THROTTLE_RATES` | запросов к API, попыток входа и регистрации в минуту | `config/settings.py` |
| `VISIT_INTERVAL_HOURS` | как часто записывается просмотр объявления одним человеком | `apps/activity/constants/` |

### Доступ

| Класс прав | Кого пускает |
|---|---|
| `AllowAny` | всех |
| `IsAuthenticated` | вошедших |
| `IsTenant`, `CanReview` | арендаторов |
| `IsLandlord` | арендодателей |
| `IsListingOwner` | владельца объявления |
| `IsBookingParty` | арендатора и арендодателя брони |
| `IsBookingLandlord` | арендодателя брони |
| `IsReviewAuthor` | автора отзыва |

| Адрес | Методы | Классы прав |
|---|---|---|
| `health/` | GET | `AllowAny` |
| `auth/register/`, `auth/login/`, `auth/refresh/`, `auth/logout/` | POST | `AllowAny` |
| `auth/me/` | GET, PATCH | `IsAuthenticated` |
| `auth/become-landlord/` | POST | `IsTenant` |
| `locations/lands/`, `locations/cities/` | GET | `AllowAny` |
| `listings/` | GET | `AllowAny` |
| `listings/` | POST | `IsLandlord` |
| `listings/{pk}/` | GET | `AllowAny` |
| `listings/{pk}/` | PATCH, DELETE | `IsLandlord` + `IsListingOwner` |
| `listings/my/` | GET | `IsLandlord` |
| `listings/{pk}/reviews/` | GET | `AllowAny` |
| `listings/{pk}/photos/` | POST | `IsLandlord` + `IsListingOwner` |
| `listings/{pk}/photos/{photo_pk}/` | DELETE | `IsLandlord` + `IsListingOwner` |
| `listings/{pk}/translations/` | GET | `IsLandlord` + `IsListingOwner` |
| `listings/{pk}/translations/{language}/` | PUT, DELETE | `IsLandlord` + `IsListingOwner` |
| `bookings/` | GET | `IsAuthenticated` |
| `bookings/` | POST | `IsTenant` |
| `bookings/incoming/` | GET | `IsLandlord` |
| `bookings/{pk}/` | GET | `IsAuthenticated` + `IsBookingParty` |
| `bookings/{pk}/confirm/`, `reject/` | POST | `IsLandlord` + `IsBookingLandlord` |
| `bookings/{pk}/cancel/` | POST | `IsAuthenticated` + `IsBookingParty` |
| `reviews/` | POST | `CanReview` |
| `reviews/{pk}/` | PATCH, DELETE | `IsAuthenticated` + `IsReviewAuthor` |
| `activity/popular-searches/`, `activity/popular-listings/` | GET | `AllowAny` |
| `schema/`, `docs/`, `schema/redoc/` | GET | `AllowAny` |

### Postman

1. Import → `docs/postman/rental.postman_collection.json`.
2. В переменную `password` впишите `SEED_USER_PASSWORD` из `.env`.
3. Запускайте папки `1 Вход` … `5 Отзыв` по порядку; папка `Справочник` — остальные адреса.

Повтор сценария — после `seed --clear`.

Права и ограничения проверяет коллекция `docs/postman/rental-rules.postman_collection.json`:

1. Import → впишите `base_url` (адрес сайта с `/api/v1`) и `password` в переменные коллекции.
2. Run: все проверки зелёные. Запускать можно повторно: свои объявления и брони коллекция закрывает сама.
   На сайте остаются пользователь `n1@x.xx` и по одному отзыву за каждый запуск.
3. Папка `11 Лимиты запросов` запускается отдельно: после неё минуту нельзя войти.

## Сайт

Папка `client/`, нужен Node.js 24. Django должен быть запущен.

```bash
cd client
npm ci            # установить зависимости
npm run dev       # сайт для разработки: http://localhost:5173/
npm run build     # собрать сайт: Django покажет его на http://127.0.0.1:8000/
npm run lint      # проверка кода
```

## Тесты и проверка кода

```bash
python manage.py test --noinput           # MySQL, контейнер db запущен
.\manage_sqlite.cmd test                  # SQLite: PowerShell, cmd
./manage_sqlite.sh test                   # SQLite: Git Bash, macOS, Linux
ruff check .
python manage.py spectacular --validate --fail-on-warn    # схема API
```

| Тест в `apps/common/tests/` | Что сторожит |
|---|---|
| `test_access.py` | права каждого адреса и таблицу «Доступ» |
| `test_docs.py` | Swagger, таблицу «API» и коллекцию Postman |
| `test_guards.py` | правила кода и переводы строк |

Новая или изменённая строка `_("...")` в коде требует перевода:

```bash
pybabel extract --ignore-dirs="tests migrations" --add-location=file --sort-by-file -o locale/django.pot apps
pybabel update -i locale/django.pot -d locale -D django -N    # впишите переводы в locale/<язык>/LC_MESSAGES/django.po
pybabel compile -d locale -D django
```

## Docker

Приложение целиком — контейнеры `db` (MySQL) и `web` (API и сайт): `http://127.0.0.1:<WEB_PORT>/`.

| Что сделать | Команда |
|---|---|
| собрать и запустить | `docker compose up -d --build --wait web` |
| посмотреть журнал | `docker compose logs web` |
| создать администратора | `docker compose exec web python manage.py createsuperuser` |
| остановить приложение | `docker compose stop web` |
| режим отладки: правки кода видны сразу | `dev.cmd` |
| сохранить копию базы в `backups/mysql.sql` | `docker compose run --rm backup` |
| вернуть базу из копии | `docker compose run --rm restore backups/mysql.sql` |

- Возврат из копии заменяет данные в базе; перед ним остановите `web`.
- `docker compose down -v` стирает базу и фото.
- `Access denied` в журнале `web` — пароль в `.env` изменён после первого запуска `db`. Верните прежний.

## Сервер

Проект выкладывает `deploy/deploy.cmd`: на новый сервер в AWS или на готовый сервер с Docker. Настройки —
`deploy/config.env`, пошаговая инструкция — [deploy/README.md](deploy/README.md).

### Автообновление

| Ветка | Что в ней | Кто меняет |
|---|---|---|
| `develop` | текущая работа | вы |
| `main` | готовый код | вы, слиянием `develop` |
| `deploy` | код для сервера | GitHub, когда проверки `main` прошли |

Сервер, на котором включено автообновление (`deploy/autoupdate.cmd`), сам берёт новый код из `deploy`.
Перед слиянием в `main` сделайте на сервере копию базы: `docker compose run --rm backup`.

### Домен и HTTPS

1. У регистратора домена создайте запись DNS типа A на IP сервера.
2. Впишите `SITE_DOMAIN` в `deploy/config.env` и запустите `deploy.cmd`. Сертификат выпускается сам.

### Свой сервер вместо AWS

| Параметр `deploy/config.env` | Что вписать |
|---|---|
| `TARGET` | `ssh` |
| `SSH_TARGET` | `root@203.0.113.5` или имя из `~/.ssh/config` |
| `APP_HOME` | отдельная папка на сервере, например `/opt/rental` |
| `SITE_DOMAIN` | домен сайта или пусто |
| `PROXY_NETWORK` | сеть Docker, если на сервере уже работает общий Caddy; иначе пусто |

С `PROXY_NETWORK` скрипт напечатает блок для `Caddyfile` — добавьте его на сервере сами.

## Перед сдачей

1. Код проверен: `ruff check .` и тесты проходят.
2. Русский текст в коде есть только в тестах и демо-данных — вывод пустой:

   ```bash
   git grep -n -P "[\x{0400}-\x{04FF}]" -- "*.py" ":(exclude)*/tests/*" ":(exclude)apps/common/demo/*"
   ```

3. Секретов нет в истории git — оба вывода пустые:

   ```bash
   git log --all --oneline -- .env
   git grep -n -P "^(SECRET_KEY|DB_PASSWORD|DB_ROOT_PASSWORD|SEED_USER_PASSWORD|SMTP_PASSWORD|GEMINI_API_KEY)=.|(SECRET_KEY|PASSWORD|API_KEY)[\x22\x27]?\s*([:=]|,\s*(default\s*=)?)\s*[\x22\x27][^\x22\x27]" $(git rev-list --all) -- ":(exclude)*/tests/*"
   ```

4. Проект запускается из чистого клона по разделу «Запуск».
5. Архив, если его просят: `git archive --format=zip --output=../rental.zip HEAD`.
