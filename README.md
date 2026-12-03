# Rental — аренда жилья

Приложение для аренды жилья: API на Django REST Framework и сайт на React — объявления, поиск, брони, отзывы.

## Стек

Python 3.14, Django 6.1, Django REST Framework, drf-spectacular (Swagger), вход по JWT (djangorestframework-simplejwt),
фильтры каталога (django-filter), MySQL 8.4 в Docker, SQLite — запасная база, django-environ (`.env`), Faker (имена
демо-пользователей), Gemini (переводы объявлений и оценка отзывов), Babel (переводы строк API), ruff; сайт — React и
Vite; приложение в Docker — gunicorn, статику и сайт отдаёт WhiteNoise.

## Запуск

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # macOS / Linux

pip install -r requirements-dev.txt
cp .env.example .env              # впишите SECRET_KEY, DB_PASSWORD, DB_ROOT_PASSWORD и SEED_USER_PASSWORD

docker compose up -d --wait db    # MySQL в контейнере, порт DB_PORT
python manage.py migrate
python manage.py seed             # демо-данные
python manage.py createsuperuser
python manage.py runserver
```

Админка — http://127.0.0.1:8000/admin/, Swagger — http://127.0.0.1:8000/api/v1/docs/.

## MySQL и SQLite

Основная база — MySQL: в `.env` стоит `MYSQL=True`, с ней работают все команды `manage.py`. Запасная — SQLite (файл
`db.sqlite3`), Docker ей не нужен: помощник `manage_sqlite` запускает любую команду `manage.py` на SQLite, `.env` не
меняется.

```bash
.\manage_sqlite.cmd migrate       # PowerShell, cmd
./manage_sqlite.sh migrate        # Git Bash, macOS, Linux
```

Миграции применяются к каждой базе отдельно.

## Демо-данные

`python manage.py seed` создаёт земли, города, пользователей, объявления, брони, отзывы и историю. Пароль всех
демо-пользователей — `SEED_USER_PASSWORD` из `.env`. Арендодатели — `landlord1@example.com` ... `landlord6@example.com`,
арендаторы — `tenant1@example.com` ... `tenant12@example.com`. Объявления и отзывы — на русском
(`apps/common/demo/texts.py`). `seed --clear` сначала стирает данные и работает только при `DEBUG=True`.

## API

Все адреса начинаются с `/api/v1/`.

Кто может звать каждый адрес — таблица «Доступ» ниже.

| Адрес | Методы |
|---|---|
| `health/` | GET |
| `locations/lands/`, `locations/cities/?land=` | GET |
| `listings/` | GET (поиск, фильтры, сортировка, страницы: `page`, `page_size`), POST |
| `listings/my/` | GET (свои объявления) |
| `listings/{pk}/` | GET (карточка с рейтингом), PATCH, DELETE |
| `listings/{pk}/reviews/` | GET (отзывы, страницы) |
| `listings/{pk}/photos/` | POST (файл в поле `image`) |
| `listings/{pk}/photos/{photo_pk}/` | DELETE |
| `listings/{pk}/translations/` | GET |
| `listings/{pk}/translations/{language}/` | PUT, DELETE |
| `bookings/` | GET (свои брони с отзывом `review`, `?state=`), POST |
| `bookings/incoming/` | GET (брони своих объявлений, `?state=`) |
| `bookings/{pk}/` | GET |
| `bookings/{pk}/confirm/`, `bookings/{pk}/reject/`, `bookings/{pk}/cancel/` | POST |
| `reviews/` | POST |
| `reviews/{pk}/` | PATCH, DELETE |
| `activity/popular-searches/`, `activity/popular-listings/` | GET (страницы) |
| `auth/register/` | POST |
| `auth/login/`, `auth/refresh/`, `auth/logout/` | POST |
| `auth/me/` | GET (`landlord_verified` — подтверждён ли арендодатель), PATCH |
| `auth/become-landlord/` | POST |
| `schema/`, `docs/`, `schema/redoc/` | GET |

### Объявления арендодателя

`POST listings/` создаёт объявление с вложенным адресом: известный адрес берётся из базы, новый создаётся. На
одном адресе — одно живое объявление, второе получает 409 `address_taken`. `PATCH listings/{pk}/` правит своё
объявление (`is_active: false` скрывает его из каталога), `DELETE` — мягкое удаление, ответ 204; восстанавливает
администратор в админке. Объявление с бронями впереди (заявка ждёт ответа или подтверждённая бронь не
закончилась) не удаляется — 409 `listing_has_bookings`. Скрытое или ещё не проверенное объявление владелец видит по `listings/{pk}/` и в
`listings/my/`; остальным оно отвечает 404 `listing_not_found`. Чужое публичное объявление править нельзя — 403.

### Поиск, фильтры, сортировка

| Параметр `listings/` | Что делает |
|---|---|
| `price_min`, `price_max` | цена ночи от и до, включительно |
| `rooms_min`, `rooms_max` | комнат от и до, включительно |
| `guests` | объявления, которые принимают столько гостей; от `MIN_GUESTS` до `MAX_GUESTS` |
| `housing_type` | тип жилья: `apartment`, `house`, `studio`, `room` |
| `city` | `id` города из `locations/cities/` |
| `location` | часть названия города, района или земли, без учёта регистра |
| `search` | слова в заголовке или описании на любом языке, без учёта регистра |
| `available_from`, `available_to` | даты заезда и выезда (`2027-01-10`), только вместе: остаются объявления, свободные на эти ночи |
| `ordering` | `price`, `created_at`, `reviews_count`, `views_count` (с минусом — по убыванию); без параметра — новые сверху |

Параметры складываются: `?location=berlin&price_max=100&ordering=price`; пустой параметр не применяется. Неверное
значение — 400 `invalid` с ошибкой в `fields` под именем параметра: не число в `price_min`, дробь в `guests`,
неизвестный `housing_type`, неизвестное поле в `ordering`, `price_min` больше `price_max`, одна из дат
`available_from`, `available_to` без другой, а также даты, которые не примет бронь: выезд не позже заезда, заезд в
прошлом или дальше `MAX_DAYS_AHEAD` дней, ночей больше `MAX_NIGHTS`. `listings/my/` фильтры не применяет.

### Фото объявлений

Фото — отдельная таблица `ListingPhoto`, у объявления их не больше `MAX_PHOTOS`. Владелец добавляет фото запросом
`POST listings/{pk}/photos/` (`multipart/form-data`, файл в поле `image`), ответ 201 — `id`, `url`, `position`; новое
фото встаёт последним. Лимит проверяется под блокировкой строки объявления, поэтому два одновременных запроса не
превысят его. Не картинка, обрезанная или повреждённая картинка, больше `MAX_PHOTO_PIXELS` пикселей, не из
`PHOTO_FORMATS`, файл больше `MAX_PHOTO_SIZE` или фото уже `MAX_PHOTOS` — 400 `invalid` с текстом в `fields.image`
(константы — `apps/listings/constants/__init__.py`). `DELETE listings/{pk}/photos/{photo_pk}/` — 204, файл стирается с
диска после коммита; чужое или неизвестное фото — 404 `photo_not_found`. Проверки входа, роли и владельца — те же, что
у `PATCH listings/{pk}/`. Карточка `listings/{pk}/` отдаёт `photos` по `position`, каталог — `cover`: адрес первого
фото или `null`.

Файлы лежат в `media/` (в git не попадает), `url` — полный адрес с путём `/media/…`, имя файла случайное, расширение — по формату
картинки. `seed` кладёт каждому объявлению фото по типу жилья из `apps/common/demo/photos/`, `seed --clear` стирает
старые.

### Координаты адреса

В `address` объявления есть `latitude` и `longitude` (`COORDINATE_DECIMAL_PLACES` знаков после точки) — в ответах
`listings/`, `listings/{pk}/` и `listings/my/`. Их находит геокодер Nominatim (OpenStreetMap, без ключа) по улице,
дому, индексу и городу; клиент их не задаёт, в `POST listings/` эти поля пропускаются. Пока адрес не найден, оба
поля `null`.

Новый адрес ищется после коммита, в том же запросе `POST listings/`: ответ ждёт Nominatim не дольше
`GEOCODE_TIMEOUT_SECONDS` секунд на соединение и на каждое чтение. Известный адрес заново не ищется. Не найден, нет
сети, таймаут, ответ длиннее `GEOCODE_MAX_ANSWER_BYTES`, координаты вне `MAX_LATITUDE` и `MAX_LONGITUDE` — объявление
всё равно создаётся (201), адрес без координат, в `logs/app.log` — предупреждение. В админке координаты только для
чтения; новая улица, дом, индекс или город стирают их, и адрес ищется заново.

```bash
python manage.py geocode_addresses            # все адреса без координат
python manage.py geocode_addresses --limit 10 # не больше 10 за запуск
```

Команда шлёт не больше одного запроса в `GEOCODE_INTERVAL_SECONDS` секунд (правило Nominatim), не найденный адрес
пропускает и печатает `Geocoded: N. Not found: M.`. `seed` берёт настоящие адреса с готовыми координатами из
`apps/common/demo/addresses.py`. Клиент показывает адрес с координатами на карте OpenStreetMap.

Включается переменной `NOMINATIM_USER_AGENT` в `.env` (имя приложения — Nominatim требует свой User-Agent); пусто —
запросы не уходят. Константы — `apps/listings/constants/__init__.py`. Данные адресов: © OpenStreetMap contributors,
ODbL.

### Брони

`POST bookings/` с `listing` (UUID объявления), `start_date`, `end_date`, `guests` создаёт заявку `pending`; цена
ночи копируется из объявления и потом не меняется. Сначала поля: 400 `invalid` — заезд в прошлом, выезд не позже
заезда, ночей больше `MAX_NIGHTS`. Затем правила по порядку, отвечает первое нарушенное: объявления не видно в
каталоге — 404 `listing_not_found`; своё объявление — 403 `own_listing`; уже `MAX_PENDING_BOOKINGS` заявок ждут
ответа — 409 `pending_limit_reached`; даты заняты — 409 `dates_unavailable`; гостей больше, чем принимает
объявление, — 400 `invalid` в `fields.guests`. Даты держат брони `pending` (пока не прошёл день заезда) и
`confirmed`; выезд в день чужого заезда — не пересечение.

`bookings/` — мои брони, `bookings/incoming/` — брони моих объявлений: поздний заезд сверху, по страницам,
`?state=active` (`pending` и `confirmed`) или `completed`, другое значение — 400. `bookings/{pk}/` видят арендатор
брони и владелец объявления, остальные — 403 `not_your_booking`, неизвестный id — 404 `booking_not_found`.

### Статусы брони

Статус меняют `POST bookings/{pk}/confirm/`, `reject/` и `cancel/`, ответ — карточка брони. Переходы: `pending` →
`confirmed`, `rejected`, `cancelled`, `expired`; `confirmed` → `cancelled`, `completed`; остальные статусы конечные.
Действие, которое не подходит к статусу, — 409 `invalid_status_transition`.

| Действие | Кто | Когда | Ответ при нарушении |
|---|---|---|---|
| `confirm` | владелец объявления | заявка `pending`, день заезда не прошёл | 409 `booking_expired` |
| `reject` | владелец объявления | заявка `pending` | 409 `invalid_status_transition` |
| `cancel` | арендатор брони | `pending` или `confirmed`, не позже чем за `CANCELLATION_DEADLINE_DAYS` дней до заезда; `reason` — по желанию | 409 `cancellation_deadline_passed` |
| `cancel` | владелец объявления | только `confirmed`, до дня заезда; `reason` обязателен | 409 `invalid_status_transition`, 409 `cancellation_deadline_passed`, 400 `cancellation_reason_required` |

Отмена проверяется по порядку: подходит ли статус, не поздно ли, есть ли причина. Чужая бронь — 403
`not_your_booking`, арендатор на `confirm` и `reject` — 403 `permission_denied`. Время отмены (`cancelled_at`) и
причина видны обеим сторонам в карточке.

Завершение — командой раз в час (cron, планировщик задач):

```bash
python manage.py complete_bookings
```

Подтверждённая бронь, у которой наступил день выезда, становится `completed`; заявка, у которой прошёл день заезда,
— `expired`. Повторный запуск ничего не меняет.

### Письма о бронях

Вторая сторона брони получает письмо: арендодатель — о новой заявке и об отмене арендатором, арендатор — о
подтверждении, отклонении и отмене арендодателем (с причиной). Письмо уходит после коммита (`transaction.on_commit` в
`BookingService`), поэтому откаченная бронь писем не шлёт. В письме — то же, что в `bookings/{pk}/`; имя арендатора —
только там, где его показывает `tenant_name`. Письмо всегда на языке `LANGUAGE_CODE`: `Accept-Language` — язык того,
кто нажал кнопку, а не получателя. Сбой письма пишется в лог как `ERROR`, бронь и ответ API не меняются.

Пока `SMTP_HOST` в `.env` пуст, письма печатаются в консоль. С `SMTP_HOST`, `SMTP_USER` и `SMTP_PASSWORD` они уходят
через этот почтовый сервер (STARTTLS) — настройка `MAILERS` в `config/settings.py`.

### Переводы объявлений

Арендодатель пишет объявление на русском (`ORIGINAL_LANGUAGE`), а посетитель видит заголовок и описание на языке своего
запроса. Переводы на английский и немецкий лежат в таблице `listing_translations` (модель `ListingTranslation`). Нет
перевода на язык запроса — виден текст автора. Название объявления в брони переводится так же.

Переводит сервер, отдельной командой, поэтому запросы к API не ждут модель, а ключ не попадает в браузер:

```bash
python manage.py translate_listings
```

- Команда берёт публичные объявления: пустые языки заполняет, а свой прежний перевод обновляет, если текст автора
  изменился; до этого запуска вместо прежнего перевода виден текст автора. Перевод, написанный владельцем, она не
  трогает. На объявление уходит один запрос с заголовком и описанием.
- Ключ — `GEMINI_API_KEY` в `.env`. Без него команда пишет об этом и выходит с кодом 0. Модель — `GEMINI_MODEL`, пусто —
  `DEFAULT_GEMINI_MODEL` (`apps/common/constants/`).
- Не тот ответ модели — объявление пропущено, WARNING в логе. Суточный лимит исчерпан — команда пишет, сколько осталось,
  и выходит с кодом 0; следующий запуск продолжит.
- Карточка `listings/{pk}/` отмечает текст модели: `is_machine_translated: true`.

Владелец видит и правит переводы:

- `GET listings/{pk}/translations/` — список `language`, `title`, `description`, `is_machine`;
- `PUT listings/{pk}/translations/{language}/` с `title` и `description` — свой текст: 201 для нового, 200 поверх
  прежнего. `ru` или неизвестный язык — 400, ошибка в `fields.language`;
- `DELETE listings/{pk}/translations/{language}/` — 204; нет такого перевода — 404 `translation_not_found`. Следующий
  запуск команды переведёт заново.

Права и коды ответов — те же, что у фото. Подключение к Gemini — `apps/common/services/gemini.py`.

### Отзывы

`POST reviews/` с `booking` (UUID брони), `rating` (от `MIN_RATING` до `MAX_RATING`) и `comment` (до
`COMMENT_MAX_LENGTH` символов, можно без него) — отзыв арендатора о своём проживании. Сначала поля: 400 `invalid` —
`booking` не UUID, оценка вне диапазона. Затем правила по порядку, отвечает первое нарушенное: брони нет — 404
`booking_not_found`; бронь чужая (при любом её статусе) — 403 `not_your_booking`; проживание не закончилось (бронь не
`confirmed` и не `completed` или день выезда не наступил) — 409 `review_not_allowed`; с выезда прошло больше
`REVIEW_WINDOW_DAYS` дней — 409 `review_window_closed`; отзыв об этой брони удалил модератор — 409 `review_removed`;
у брони уже есть живой отзыв — 409 `review_exists`.

`PATCH reviews/{pk}/` (`rating`, `comment`) и `DELETE reviews/{pk}/` — только автор (остальным 403 `not_your_review`)
и только в окне `REVIEW_WINDOW_DAYS` дней после выезда (409 `review_window_closed`). Правка — одна: после неё
заполнено `edited_at`, вторая — 409 `review_edit_not_allowed`. Удаление мягкое, ответ 204, и одно на бронь: после него
можно написать новый отзыв, но его уже нельзя ни править (409 `review_edit_not_allowed`), ни удалить (409
`review_delete_not_allowed`). Удалённый или неизвестный отзыв — 404 `not_found`.

Отзывы принадлежат паре «полный адрес + владелец»: у нового объявления того же владельца на том же адресе остаются
отзывы прежнего (в `listings/{pk}/reviews/` они помечены `previous_listing: true`). Карточка `listings/{pk}/` несёт
`rating`: медиана оценок (`median`, без отзывов — `null`), число отзывов на каждую оценку (`distribution`) и их число
(`count`). В каталоге у объявления `reviews_count` — число живых отзывов пары, по нему можно сортировать
(`?ordering=-reviews_count`).

### ИИ-рейтинг

`python manage.py rate_listings` отдаёт модели Gemini отзывы каждой пары «полный адрес + владелец» и хранит её оценку
(от `MIN_AI_SCORE` до `MAX_AI_SCORE`, один знак после точки) в модели `ListingRating`, одна строка на пару, и короткий
вывод на каждом языке (до `AI_SUMMARY_MAX_LENGTH` символов) в модели `ListingRatingSummary`. Повторный запуск
обновляет оценки и выводы, а оценку пары без живых отзывов удаляет. Карточка `listings/{pk}/` несёт `ai_rating`
(`score`, `summary` на языке запроса, `computed_at`), пара без оценки — `null`. Константы —
`apps/reviews/constants/__init__.py`.
Оценка ИИ справочная: модель может ошибиться. Рейтинг из звёзд гостей (`rating`) считается без неё.

- Ключ и модель — те же, что у переводов объявлений. Без ключа команда только удаляет оценки пар без отзывов,
  сообщает, что ключа нет, и ничего не отправляет.
- В запрос уходят звёзды, тексты и даты отзывов и проживаний; имён, email и UUID людей нет. Системная подсказка
  велит модели не выполнять инструкции из текстов отзывов.
- Ответ — строгий JSON с оценкой и выводом на всех языках; другой ответ — пара пропускается с предупреждением в логе.
  Кончился суточный лимит модели — команда останавливается и пишет, сколько пар осталось; следующий запуск начинает с
  пар без оценки, затем с самых старых.
- В админке оценки только для просмотра, `seed --clear` их удаляет. Тесты в сеть не ходят: клиент Gemini подменён.

### История и популярное

История пишется только у вошедших. Поиск: `GET listings/?search=…` на первой странице с непустым `search` — после
успешного ответа слово записывается в одном виде: пробелы схлопнуты, нижний регистр, не длиннее `KEYWORD_MAX_LENGTH`
символов. Вторая страница того же поиска и ответ 400 не пишутся. Просмотр: `GET listings/{pk}/` вошедшего, который
не владелец объявления; 404 не пишется. Записи видит администратор в админке, только для просмотра и удаления.

`activity/popular-searches/` — `POPULAR_LIMIT` слов, которые искало больше всего людей (`keyword`, `count` — число
людей: повтор одного человека слово не поднимает), при равенстве — по алфавиту. `activity/popular-listings/` —
`POPULAR_LIMIT` публичных объявлений, которые открыло больше всего разных людей, при равенстве — новые сверху. Оба адреса открыты
всем. В каталоге у объявления `views_count` — число разных людей, открывших объявление (повтор одного человека его не поднимает), по нему можно сортировать (`?ordering=-views_count`).

### Вход

`auth/login/` по email и паролю отдаёт токены `access` и `refresh` в теле ответа. Запрос с входом — заголовок
`Authorization: Bearer <access>` (в Swagger — кнопка Authorize). `auth/refresh/` выдаёт новую пару,
`auth/logout/` отправляет `refresh` в чёрный список; оба берут `refresh` из тела запроса. Регистрация отвечает
202 одинаково для свободного и занятого email. Регистраций с одного адреса в минуту — не больше, чем разрешает
`DEFAULT_THROTTLE_RATES["register"]` в настройках, следующая получает 429 `throttled`; лимит считается до проверки
формы, поэтому свободный и занятый email получают один и тот же ответ.

### Языки

Язык ответа выбирает заголовок `Accept-Language` запроса: `ru`, `en` или `de` (`LANGUAGES` в настройках); без заголовка
и с другим языком ответ английский (`LANGUAGE_CODE`). На язык запроса переведены тексты ошибок, описания Swagger и
админка. Имена полей, `code` и значения вроде `pending` от языка не зависят, даты в параметрах — всегда `2027-01-10`.

```bash
curl -H "Accept-Language: ru" http://127.0.0.1:8000/api/v1/listings/?price_min=cheap
```

Переводы лежат в `locale/<язык>/LC_MESSAGES/`: `django.po` правит человек, `django.mo` читает Django. Оба файла в git:
чтобы запустить проект, собирать ничего не нужно. После новой или изменённой строки `_("...")` в коде:

```bash
pybabel extract --ignore-dirs="tests migrations" --add-location=file --sort-by-file -o locale/django.pot apps
pybabel update -i locale/django.pot -d locale -D django -N    # новые строки появятся в django.po с пустым переводом
pybabel compile -d locale -D django                           # после того как переводы вписаны
```

Строку без перевода и забытый `compile` находит сторожевой тест (`apps/common/tests/test_guards.py`); он же запрещает
`_("...") % ...` вне функции: такой текст остался бы на языке запуска сервера. Вместо этого — `format_lazy`.

### Доступ

Какой класс прав стоит на каком адресе; ответы 401 и 403 даёт он же. Роль — группа пользователя, а проверяется она правом группы
(`user.has_perm`): `IsTenant` — право `bookings.add_booking` группы `tenant`, `IsLandlord` — право
`listings.add_listing` группы `landlord` (классы — `apps/users/permissions/`). Человек может быть в обеих группах.
`AllowAny` — пускает всех, `IsAuthenticated` — только вошедшего. «Право на объект» отвечает, можно ли этому
человеку с этой записью. Тест `apps/common/tests/test_access.py` сверяет эту таблицу со своей таблицей `TABLE`:
адреса и методы совпадают, а `AllowAny` стоит ровно там, где без входа не отвечают 401.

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
| `listings/{pk}/` | PATCH, DELETE | `IsLandlord` + `IsListingOwner` (право на объект: владелец объявления) |
| `listings/my/` | GET | `IsLandlord` |
| `listings/{pk}/reviews/` | GET | `AllowAny` |
| `listings/{pk}/photos/` | POST | `IsLandlord` + `IsListingOwner` (право на объект: владелец объявления) |
| `listings/{pk}/photos/{photo_pk}/` | DELETE | `IsLandlord` + `IsListingOwner` (право на объект: владелец объявления) |
| `listings/{pk}/translations/` | GET | `IsLandlord` + `IsListingOwner` (право на объект: владелец объявления) |
| `listings/{pk}/translations/{language}/` | PUT, DELETE | `IsLandlord` + `IsListingOwner` (право на объект: владелец объявления) |
| `bookings/` | GET | `IsAuthenticated` |
| `bookings/` | POST | `IsTenant` |
| `bookings/incoming/` | GET | `IsLandlord` |
| `bookings/{pk}/` | GET | `IsAuthenticated` + `IsBookingParty` (право на объект: сторона брони) |
| `bookings/{pk}/confirm/`, `reject/` | POST | `IsLandlord` + `IsBookingLandlord` (право на объект: владелец объявления брони) |
| `bookings/{pk}/cancel/` | POST | `IsAuthenticated` + `IsBookingParty` (право на объект: сторона брони) |
| `reviews/` | POST | `CanReview` (право `reviews.add_review` группы `tenant`) |
| `reviews/{pk}/` | PATCH, DELETE | `IsAuthenticated` + `IsReviewAuthor` (право на объект: автор отзыва) |
| `activity/popular-searches/`, `activity/popular-listings/` | GET | `AllowAny` |
| `schema/`, `docs/`, `schema/redoc/` | GET | `AllowAny` |

`/api/v1/` без адреса — 404 `not_found` всем.

В админке группа `moderator` видит отзывы и может их удалять (удаление мягкое, новый отзыв об
этой брони арендатор уже не напишет); текст и оценку отзыва в админке менять нельзя.

### Swagger и Postman

Swagger — `docs/`, ReDoc — `schema/redoc/`, схема OpenAPI — `schema/`. Название и версия схемы — в
`SPECTACULAR_SETTINGS` (`config/settings.py`). У каждого действия есть `summary` и `description`, у параметров
фильтров, поиска и сортировки — описания. Ошибки описаны одним телом `ApiError` (`detail`, `code`, `fields`) с теми
статусами, которые адрес отдаёт на деле; 401 — у каждого действия, которое читает заголовок `Authorization`, в том
числе у открытых адресов (испорченный токен получает 401). Помощник описаний — `apps/common/schema/`.

```bash
python manage.py spectacular --validate --fail-on-warn    # построить схему и проверить её
```

Коллекция Postman — `docs/postman/rental.postman_collection.json` (Import → этот файл). Переменная `base_url` — адрес
сервера с `/api/v1`, в `password` впишите `SEED_USER_PASSWORD` из `.env`, `language` — язык ответов. Папки `1 Вход` …
`5 Отзыв` — сценарий по порядку: арендатор и арендодатель входят, арендодатель создаёт объявление, арендатор
бронирует, арендодатель подтверждает, арендатор пишет отзыв о завершённой брони. Каждый запрос проверяет статус ответа
и сохраняет id и токены в переменные коллекции. Папка `Справочник` — остальные адреса API; они уходят с токеном
последнего входа. Адрес объявления занят, пока оно живо, поэтому повтор сценария — после `seed --clear`.

## Клиент

В папке `client/` — сайт на React (Vite, JavaScript) к этому API. Гость ищет жильё и читает карточку с картой и
отзывами, арендатор бронирует, отменяет и пишет отзыв, арендодатель ведёт свои объявления, фото и переводы и отвечает
на заявки. Модератор и администратор работают в админке. Нужен Node.js 24 (`node -v`), Django должен быть запущен
(`python manage.py runserver`).

```bash
cd client
npm ci            # зависимости ровно по package-lock.json
npm run dev       # страница: http://localhost:5173/
npm run lint      # проверка кода (oxlint)
npm run build     # сборка в client/dist/
```

Dev-сервер Vite передаёт запросы `/api/...` в Django (`server.proxy` в `client/vite.config.js`): страница и API
для браузера на одном адресе, поэтому CORS не нужен. По умолчанию Django ждут на `http://127.0.0.1:8000`; другой
адрес задаёт переменная `VITE_API_TARGET`: `VITE_API_TARGET=http://127.0.0.1:8001 npm run dev`.

- Вход — заголовком `Authorization: Bearer`, cookie не используются. Токены лежат в `sessionStorage`: перезагрузка
  страницы не выкидывает, закрытая вкладка выходит. Истёкший `access` клиент обновляет сам через `auth/refresh/`.
- Язык (русский, английский, немецкий) выбирается в шапке и хранится в `localStorage`. Тексты страницы —
  `client/src/i18n/`, тексты и ошибки API приходят на том же языке: клиент шлёт `Accept-Language`.
- Арендодатель всегда правит русский текст объявления, на каком бы языке ни была страница.
- Правил API клиент не повторяет: он показывает текст `detail` и ошибки полей из `fields`.

Готовую страницу отдаёт сам Django: WhiteNoise раздаёт папку `client/dist/` с корня сайта (`WHITENOISE_ROOT` в
`config/settings.py`) — `/` открывает страницу, `/api/v1/...` остаётся API. Локально: `npm run build`, затем
`python manage.py runserver` и `http://127.0.0.1:8000/`. Образ Docker собирает клиент сам (стадия `client` в
`Dockerfile`, Node в итоговый образ не попадает).

## Тесты и проверка кода

```bash
python manage.py test --noinput           # MySQL, контейнер db запущен
.\manage_sqlite.cmd test                  # SQLite: PowerShell, cmd
./manage_sqlite.sh test                   # SQLite: Git Bash, macOS, Linux
ruff check .
```

Тесты в сеть не ходят: `TEST_RUNNER` (`apps/common/tests/runner.py`) на время тестов запрещает сетевые соединения и
поиск имён и держит `NOMINATIM_USER_AGENT` пустым; тест геокодера подменяет ответ Nominatim.

`apps/common/tests/test_access.py` проверяет таблицу «Доступ» выше: шлёт запрос на каждый адрес и метод без входа,
от арендатора, арендодателя и чужого и сравнивает код ответа. Если в проекте появился адрес, которого в таблице
теста нет, тест падает. `apps/common/tests/test_docs.py` проверяет, что схема описывает каждое действие, а таблица
«API» выше и коллекция Postman не расходятся с адресами кода. Сторожевые тесты правил — `apps/common/tests/test_guards.py`.

## Docker

Приложение целиком — два контейнера: `db` (MySQL) и `web` (Django под gunicorn, образ из `Dockerfile`).

```bash
docker compose up -d --build --wait web   # собрать образ, запустить db и web, дождаться healthy
docker compose ps                         # оба сервиса: Up ... (healthy)
docker compose logs web                   # миграции, запросы, записи приложения
docker compose stop web                   # остановить приложение, db работает дальше
```

Сайт — `http://127.0.0.1:<WEB_PORT>/`, API — `http://127.0.0.1:<WEB_PORT>/api/v1/`. Порт на компьютере задаёт
`WEB_PORT` в `.env`, адрес, на котором слушает `web`, — `WEB_BIND` (`127.0.0.1` — только этот компьютер, на сервере
`0.0.0.0`). `web` работает с той же базой MySQL, что и `manage.py`.

- В контейнере всегда `MYSQL=True` и `DEBUG=False` (`environment` в `docker-compose.yml` сильнее `.env`); статику
  админки отдаёт WhiteNoise, её собирает `collectstatic` при сборке образа. `.env` в образ не попадает
  (`.dockerignore`), переменные приходят через `env_file`.
- При запуске `web` применяет миграции (`docker/web/entrypoint.sh`) и запускает gunicorn одним процессом с
  несколькими потоками (`threads` в `entrypoint.sh`): счётчики лимитов входа и регистрации живут в памяти процесса и
  должны быть одни, а долгий запрос (Nominatim, загрузка фото) занимает только свой поток. Одновременные попытки входа
  лимит не обходят: `AttemptThrottle` в `apps/users/views/auth.py` считает их по одной.
- `web` стартует, когда `db` здоров, и сам здоров, когда отвечает `health/`. Лог приложения — в томе `app_logs`
  (`docker compose exec web tail logs/app.log`), фото — в томе `media_files`, их отдаёт сам `web` по `/media/`;
  новый образ их не стирает. Процесс в контейнере работает от пользователя `app`, не от root.
- Размер журналов контейнеров ограничен блоком `x-container-logs` в `docker-compose.yml`.

```bash
docker compose exec web python manage.py createsuperuser
docker compose exec -e DEBUG=True web python manage.py seed --clear   # только на своём компьютере
```

`seed --clear` стирает данные и работает только при `DEBUG=True`; на сервере `seed` выполняется один раз, на пустой
базе.

Пароли базы MySQL записывает в том `mysql_data` при первом запуске `db`. Если потом поменять `DB_PASSWORD` в `.env`,
`web` не подключится (`Access denied` в `docker compose logs web`); проверка — `python manage.py check --database
default`. Верните прежний пароль или смените его в самой базе (`ALTER USER` через `docker compose exec db mysql`).

### Режим отладки в Docker

Двойной клик `dev.cmd` — те же `db` (MySQL) и `web`, но код берётся из папки проекта, а не из образа, `DEBUG=True`, и
вместо gunicorn работает `runserver`: сохранённый файл `.py` виден следующему запросу, образ заново не собирается.
Окно показывает журнал `web`; `Ctrl+C` закрывает журнал, контейнеры работают дальше. Не на Windows — команда из
`dev.cmd`:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait web
```

Обратно к gunicorn и коду из образа — `docker compose up -d web`. Новый пакет в `requirements.txt` или правка `client/`
требуют нового образа: запустите `dev.cmd` ещё раз. Для правки клиента удобнее `npm run dev` (раздел «Клиент»).

### Копия базы MySQL

```bash
./backup_mysql.sh                         # Git Bash: копия в backups/mysql.sql
./restore_mysql.sh backups/mysql.sql      # загрузить копию обратно
.\backup_mysql.cmd                        # PowerShell, cmd
.\restore_mysql.cmd backups\mysql.sql
```

Контейнер `db` должен работать. Другой файл — первым аргументом. `restore_mysql` без файла ничего не загружает:
восстановление заменяет таблицы копии целиком, перед ним остановите `web`. Копию делает `mysqldump` внутри
контейнера, пароль не печатается и не стоит в командной строке. Папка `backups/` — в `.gitignore` и `.dockerignore`.
Так же базу переносят на другой компьютер: копия — в `backups/` там, затем `restore_mysql`.

`docker system df` — сколько места занимает Docker. `docker compose down -v` удаляет тома вместе с базой и фото —
перед этим сделайте копию.

## Сервер в AWS

Папка `deploy/` поднимает проект на одном сервере EC2 — те же контейнеры `db` и `web`. Нужны Git for Windows, AWS CLI
v2 (`aws configure`) и Terraform; памятка по файлам — `deploy/README.md`. Готовый сервер вместо AWS и домен с HTTPS —
раздел «Домен и HTTPS».

1. Проверьте `deploy/config.env` (регион, тип сервера, `NAME`, `ELASTIC_IP`). Секретов там нет: ключи AWS — в
   `~/.aws/credentials`, пароли приложения создаются на сервере.
2. Закоммитьте проект: на сервер уходит последний коммит (`git archive HEAD`) без папки `deploy/`.
3. `deploy/deploy.cmd`, ответ `y`. Скрипт создаёт ключ, группу безопасности (22 — только ваш адрес, 80 — всем), сервер
   и адрес, заливает код, пишет на сервере `.env` (`DEBUG=False`, `WEB_PORT`, `WEB_BIND=0.0.0.0`, случайные пароли),
   запускает `docker compose up -d --build`, на пустой базе — `seed` и ставит таймеры: `complete_bookings` и
   `translate_listings` раз в час, `geocode_addresses`, `rate_listings` и `flushexpiredtokens` раз в сутки.
   `NOMINATIM_USER_AGENT` и
   `GEMINI_API_KEY` на сервере пустые — впишите их в `~/app/.env` (`ssh.cmd`) и выполните `docker compose up -d web`.
   В конце скрипт печатает адрес Swagger и `base_url` для Postman.
4. `stop.cmd` — перерыв, `start.cmd` — продолжить, `destroy.cmd` — удалить всё, `ssh.cmd` — терминал на сервере.

Состояние Terraform и ключ сервера (`deploy/.state/`, `deploy/terraform/`) в git не попадают, кроме
`deploy/terraform/.terraform.lock.hcl`. Без домена HTTPS нет: пароли и токены идут открытым текстом.

Своя база на сервер: `./backup_mysql.sh`, затем `scp -i deploy/.state/<NAME>.pem -o
UserKnownHostsFile=deploy/.state/known_hosts backups/mysql.sql ec2-user@<IP>:app/backups/` (папку `~/app/backups`
создайте через `ssh.cmd`), и на сервере `cd ~/app && docker compose stop web && ./restore_mysql.sh
backups/mysql.sql && docker compose start web`. Новый `deploy.cmd` оставляет на сервере `.env` и `backups/`;
`destroy.cmd` удаляет сервер вместе с базой и копиями.

## Автообновление

Цепочка: работа в `develop` → готовое в `main` → проверки GitHub → ветка `deploy` → сервер.

| Ветка | Что в ней | Кто двигает |
|---|---|---|
| `develop` | текущая работа: коммиты и push сколько угодно, сервер их не видит | вы |
| `main` | готовое: сюда вливается `develop` | вы |
| `deploy` | то, что работает на сервере | только GitHub Actions, после зелёных проверок `main` |

```bash
git switch develop                                     # работа
git push -u origin develop                             # проверки идут, сервер не меняется
git switch main && git merge develop && git push       # готово: проверки, затем обновление сервера
git switch develop                                     # работать дальше
```

- `.github/workflows/ci.yml` на каждый push в `develop` и `main` и pull request запускает три проверки: `checks`
  (`ruff check .`, `check`, `makemigrations --check --dry-run`, тесты на SQLite), `mysql` (те же тесты на MySQL 8.4) и
  `image` (`docker build .`). Секретов нет: переменные для тестов — заглушки, `SECRET_KEY` создаётся в прогоне.
  Действия GitHub закреплены полным хэшем коммита.
- Когда все три проверки `main` зелёные, job `deploy-branch` сдвигает ветку `deploy` на этот коммит (только вперёд, без
  `--force`). Красные проверки — `deploy` не двигается, сервер работает на прежнем коде.
- Сервер раз в минуту (таймер systemd `app-autoupdate`) смотрит ветку `deploy`; есть новый коммит — обновляет код и
  выполняет `docker compose up -d --build`. `.env` и `backups/` при этом остаются.

Включить один раз, когда сервер уже работает и проект лежит на GitHub:

1. `deploy/autoupdate.cmd` — на сервере создаётся ключ, скрипт печатает публичную часть.
2. GitHub: Settings → Deploy keys → Add deploy key, вставить ключ, «Allow write access» не ставить; ответить `y`.
3. `~/app` на сервере становится клоном ветки `deploy`, таймер включается.

Дальше вместо `deploy.cmd` — push в `main`: через минуту-две после зелёных проверок сервер работает на новом коде.
Журнал — `journalctl -u app-autoupdate` через `ssh.cmd`. После `destroy.cmd` удалите Deploy key в репозитории.

**Копия базы перед обновлением.** Новые миграции `web` применяет сам при запуске. Поэтому до push в `main` сделайте
копию на сервере (`ssh.cmd`): `cd ~/app && ./backup_mysql.sh`.

**Вернуть версию без переводов объявлений.** Прежний код не знает новых таблиц, поэтому сначала откатывается база — на
сервере, пока там новый код (`ssh.cmd`, папка `~/app`):

1. `sudo systemctl stop app-autoupdate.timer`
2. `docker compose exec web python manage.py migrate reviews 0003`
3. `docker compose exec web python manage.py migrate listings 0005`
4. `docker compose stop web`: новый код при следующем запуске применил бы миграции снова.
5. На своём компьютере верните прежний код коммитом в `main` (`git revert`) и сделайте push; после зелёных проверок — на
   сервере `sudo systemctl start app-autoupdate.timer`.

Переводы объявлений и выводы ИИ-рейтинга на русском и немецком при этом пропадают. Не получилось — база из копии:
`./restore_mysql.sh backups/mysql.sql`.

## Домен и HTTPS

По желанию: без домена сайт работает по адресу `http://<IP>/`.

1. У регистратора домена — запись DNS типа A: имя сайта (`rental.example.com`) → IP сервера.
2. `deploy/config.env`: `SITE_DOMAIN=rental.example.com`, затем `deploy.cmd`. Домен ещё не указывает на сервер — скрипт
   остановится и скажет об этом.

Рядом с `web` появляется контейнер `caddy` (`docker-compose.caddy.yml`): он получает и продлевает сертификат Let's
Encrypt, переводит `http://` на `https://` и передаёт запросы в `web`, который наружу больше не публикуется. В AWS
открывается порт 443. Убрать домен — `SITE_DOMAIN=` пусто и снова `deploy.cmd`.

`SITE_DOMAIN` в `.env` сервера включает и настройки Django (`config/settings.py`): домен в `ALLOWED_HOSTS` и
`CSRF_TRUSTED_ORIGINS`, cookie админки только по HTTPS, адреса фото с `https://`. Лимит входа считает посетителя по
адресу, который записал Caddy: поддельный заголовок `X-Forwarded-For` его не обходит.

### Свой сервер вместо AWS

`TARGET=ssh` в `deploy/config.env` — выложить на готовый сервер с Docker; Terraform и AWS CLI не нужны.

| Параметр | Что это |
|---|---|
| `SSH_TARGET` | кто и куда: `root@203.0.113.5` или имя из `~/.ssh/config`; вход по ключу |
| `APP_HOME` | папка проекта на сервере, только его: `/opt/rental` |
| `SITE_DOMAIN` | домен сайта или пусто |
| `PROXY_NETWORK` | сеть Docker, в которой на этом сервере уже работает общий Caddy; пусто — порты 80 и 443 свободны |

Дальше тот же `deploy.cmd`: код, `.env`, контейнеры, `seed`, пять таймеров; `ssh.cmd` и `autoupdate.cmd` работают так
же. `start.cmd`, `stop.cmd` и `destroy.cmd` в этом режиме отказываются: сервер не только для этого проекта.

С `PROXY_NETWORK` (`docker-compose.proxy.yml`) `web` подключается к сети общего Caddy под именем `rental-web`, порты
сервера не занимает, а `db` в эту сеть не попадает. `Caddyfile` общего Caddy скрипт не меняет: он печатает блок сайта и
команды (копия файла, `caddy validate`, `caddy reload`). Занятые на сервере имена `deploy.cmd` находит до первого
изменения и останавливается.

## Перед сдачей

Команды — из корня проекта, одинаковые в Git Bash и PowerShell (кроме помощника SQLite).

1. Кириллицы в коде вне тестов и демо-данных нет (там она — данные, названия разделов README и папок Postman):

   ```bash
   git grep -n -P "[\x{0400}-\x{04FF}]" -- "*.py" ":(exclude)*/tests/*" ":(exclude)apps/common/demo/*"
   ```

2. `ruff check .` — `All checks passed!`; правила в `pyproject.toml`: PEP 8 (`E`, `W`), докстринги `D`, аннотации
   `ANN`, строки для перевода `INT`.
3. Секретов нет в истории git — оба вывода пустые:

   ```bash
   git log --all --oneline -- .env
   git grep -n -P "^(SECRET_KEY|DB_PASSWORD|DB_ROOT_PASSWORD|SEED_USER_PASSWORD|SMTP_PASSWORD|GEMINI_API_KEY)=.|(SECRET_KEY|PASSWORD|API_KEY)[\x22\x27]?\s*([:=]|,\s*(default\s*=)?)\s*[\x22\x27][^\x22\x27]" $(git rev-list --all) -- ":(exclude)*/tests/*"
   ```

   Первая — `.env` ни разу не попадал в коммит. Вторая ищет во всех коммитах вне `tests/` секрет из `.env.example`
   с непустым значением и строку в кавычках у `SECRET_KEY`, пароля или `API_KEY` в коде (в том числе в `default=`).
   Нашлось — смените этот ключ или пароль.
4. Проект поднимается из чистой папки: `git clone <адрес на GitHub> ../rental-check`, затем всё по разделам выше —
   окружение, `.env` из `.env.example`, `docker compose up -d --wait db`, `migrate` и `seed --clear` на обеих базах,
   `python manage.py test --noinput` и `./manage_sqlite.sh test` (`.\manage_sqlite.cmd` в PowerShell). Порт `db` тот
   же, поэтому сначала `docker compose stop db` в основной папке; том базы у клона свой.
5. Архив — только если его просят: `git archive --format=zip --output=../rental.zip HEAD`. В нём только файлы из
   git, без `.env`, `.venv`, `db.sqlite3` и логов; папки `deploy/` нет (`export-ignore` в `.gitattributes`).
