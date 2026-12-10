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
| Арендодатель | `l1@x.xx` … `l6@x.xx`; `l1` и `l2` ещё и арендаторы; у `l5` есть объявление с отзывами (один плохой) и без броней впереди — его можно удалить |
| Арендатор | `t1@x.xx` … `t12@x.xx` |

### Настройки в `.env`

Обязательные — четыре переменные из команды выше. Остальные включают дополнительные возможности:

| Переменная | Что даёт | Если пусто |
|---|---|---|
| `NOMINATIM_USER_AGENT` | координаты адресов и карта | адреса сохраняются без координат |
| `GEMINI_API_KEY` | переводы объявлений и ИИ-рейтинг | новые переводы и оценки не создаются |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `DEFAULT_FROM_EMAIL` | письма уходят на почту — раздел [Почта](#почта) | письма печатаются в консоль |

### Почта

Сайт пишет письма: ссылку для подтверждения почты после регистрации, ссылку на новый пароль, предупреждение
владельцу почты, на которую кто-то регистрировался, и письма о бронях.

| Переменная | Что вписать |
|---|---|
| `SMTP_HOST` | почтовый сервер, например `smtp.gmail.com` |
| `SMTP_PORT` | порт почтового сервера; пусто — 465 с SSL, любой другой порт (обычно 587) — со STARTTLS |
| `SMTP_USER`, `SMTP_PASSWORD` | вход на почтовый сервер |
| `DEFAULT_FROM_EMAIL` | отправитель, `Rental <noreply@ваш-домен>`: адрес, который почтовый сервер принимает как отправителя |

- `SMTP_HOST` пуст — письма печатаются в консоль процесса Django: окно `runserver` или `docker compose logs web`.
  Отправитель тогда `Rental <noreply@localhost>`.
- `SMTP_HOST` задан, а `DEFAULT_FROM_EMAIL` пуст — приложение не запускается (`ImproperlyConfigured`).
- Письмо сначала попадает в очередь — таблицу `OutboxMail` (`to`, `subject`, `body`, `created_at`, `sent_at`, `attempts`,
  `last_error`, `is_reset_request`) — в той же транзакции, что и действие, которое его вызвало; после коммита его
  отправляет фоновый поток. Откат транзакции не оставляет письма. Ответ API не ждёт почтовый сервер и не меняется, если
  тот не ответил.
- `is_reset_request` — строка запроса нового пароля (`auth/password-reset/`): пишется для любого email, без темы и
  текста, чтобы запрос делал одинаковую работу, есть такой человек или нет. Тему и текст со ссылкой пишет отправитель,
  если email принадлежит активному пользователю; иначе он удаляет строку.
- Письмо, которое не ушло (почтовый сервер не ответил или процесс остановился), остаётся в очереди с `attempts` и
  `last_error`; его отправляет команда `python manage.py send_mails [--limit N]`, на сервере её запускает таймер
  `send-mails` каждые 10 минут. Письмо, отклонённое `MAIL_ATTEMPTS` раз, больше не пробуется.
- Адрес в ссылках писем берётся из настроек, не из заголовка запроса: `SITE_DOMAIN` — `https://<домен>/`, иначе
  `http://<первый адрес из ALLOWED_HOSTS>:<WEB_PORT>/` (порт 80 не пишется). Со значениями `.env.example` это
  `http://127.0.0.1:8000/`, на сервере без домена — `http://<IP сервера>/`. `*` в `ALLOWED_HOSTS` пропускается,
  `.домен` даёт `домен`.

### Команды `manage.py`

| Команда | Что делает | На сервере |
|---|---|---|
| `seed` | создаёт демо-данные; если демо-пользователи уже есть, добавляет только недостающие земли, города и демо-пользователей, пишет `Demo data is already there` и завершается без ошибки — объявления, брони и история не удваиваются; каждому демо-объявлению пишет переводы на английский и немецкий (`Listing translations: N created`, повторный запуск дописывает недостающие) и ИИ-рейтинг каждой паре «адрес + владелец» с отзывами — из готовых текстов `apps/common/demo/texts.py` на трёх языках, без вызова Gemini (`AI ratings: N created from demo texts`; в админке модель — `demo texts`) | один раз, на пустой базе |
| `seed --clear` | стирает данные и создаёт заново; только при `DEBUG=True` | запрещена |
| `clear_demo` | показывает, что удалит `--yes`; ничего не меняет | можно |
| `clear_demo --yes` | удаляет демо-пользователей и всё, что от них зависит, вместе с файлами фото; брони и отзывы других людей о демо-объявлениях уходят вместе с объявлением, брони демо-арендаторов на чужие объявления — вместе с арендатором; `clear_demo` называет их отдельными строками (`of them other people's bookings of demo listings`, `of them demo tenants' bookings of other people's listings`), считает адреса, которыми больше никто не пользуется (`addresses nobody else uses`), и записи истории (`history records`); настоящие пользователи, администраторы и сотрудники остаются | можно |
| `complete_bookings` | завершает прошедшие брони, закрывает заявки без ответа (`expired`) и пишет их арендаторам | каждый час |
| `send_mails [--limit N]` | отправляет письма из очереди `OutboxMail`, старые первыми, не больше `SEND_MAILS_LIMIT` за запуск или `N`; печатает `Sent: N. Failed: M.` | каждые 10 минут |
| `translate_listings` | переводит объявления на английский и немецкий | каждый час |
| `rate_listings` | считает ИИ-рейтинг по отзывам: только пары с новыми, изменёнными или удалёнными отзывами, поэтому демо-рейтинги остаются, пока к паре не придёт новый отзыв | раз в сутки |
| `geocode_addresses` | ищет координаты адресов, у которых их нет | раз в сутки |
| `flushexpiredtokens` | удаляет просроченные токены входа | раз в сутки |

Демо-пользователи — те, кого находит `apps/common/demo/people.py: demo_users()`: почта домена `DEMO_EMAIL_DOMAIN` (константа в `apps/common/constants/`). Суперпользователи и сотрудники демо не бывают, даже с такой почтой. Демо-данные — эти люди и всё, что от них зависит: их объявления с фото, переводами и ИИ-рейтингом, брони и отзывы (в том числе чужие о демо-объявлениях), просмотры и поиски. Это правило общее для `seed` и `clear_demo`.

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
| `auth/register/` | POST | регистрация; на почту приходит ссылка для подтверждения |
| `auth/confirm-email/` | POST | подтвердить почту: `token` из ссылки письма и пароль регистрации |
| `auth/password-reset/` | POST | забыли пароль: ссылка на новый пароль приходит на почту |
| `auth/password-reset/confirm/` | POST | новый пароль: `token` из ссылки письма и пароль дважды |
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
| `bookings/` | GET, POST | свои брони, `can_review` — можно ли оставить отзыв, `can_cancel` — можно ли ещё отменить; новая заявка |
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
| Модератор | подтверждать арендодателей, удалять отзывы, фото и переводы объявлений | группа `moderator`, работа в админке |
| Администратор | управлять данными в админке | `createsuperuser` |

Объявления видны в каталоге, когда модератор подтвердил арендодателя.

### Регистрация и подтверждение почты

1. `auth/register/` отвечает 202 на любую почту: свободную, неподтверждённую и подтверждённую.
2. На свободную почту приходит письмо со ссылкой `<сайт>/#/confirm-email?token=<token>`. Ссылка работает один раз
   и живёт `EMAIL_CONFIRMATION_HOURS`.
3. Страница сайта по ссылке просит пароль регистрации и отправляет `auth/confirm-email/` с `token` и `password` —
   ответ 200, теперь можно войти.
4. Пока почта не подтверждена, вход отвечает 401 `no_active_account` — так же, как на неверный пароль.

- Повторная регистрация на неподтверждённую почту заменяет имя, фамилию, пароль и роль и присылает новую ссылку;
  старые ссылки перестают работать.
- Регистрация на подтверждённую почту ничего не меняет, а владельцу почты приходит письмо со ссылкой на новый пароль.
- Неверный, чужой, истёкший или уже использованный `token`, неверный пароль — 400 `invalid_token`.

### Забыли пароль

1. `auth/password-reset/` с `email` отвечает 202 на любую почту. Владельцу почты, если его аккаунт не отключён,
   приходит ссылка `<сайт>/#/new-password?token=<token>`; она работает один раз и живёт `PASSWORD_RESET_MINUTES`.
2. `auth/password-reset/confirm/` с `token`, `password` и `password2` ставит новый пароль, подтверждает почту и
   отзывает все `refresh`-токены человека — ответ 200. Пароль проверяется так же, как при регистрации. Ссылка
   работает один раз.
3. Если почта не была подтверждена, имя, фамилию и роль `landlord` мог вписать тот, кто регистрировался последним, —
   сброс очищает их: владелец почты получает аккаунт арендатора без имени и дописывает его в профиле.

### Токен из письма — напрямую в API

В письме только ссылка; `token` — её часть после `token=`. Страницы сайта отправляют его сами, но API принимает его и
без сайта:

- Swagger: `POST /api/v1/auth/confirm-email/` или `POST /api/v1/auth/password-reset/confirm/` → Try it out → вставьте
  `token` в тело запроса.
- Postman: коллекция `rental-rules`, запросы 3.11 (`confirm-email`) и 3.14 (`password-reset/confirm`): замените
  `wrong-token` в теле на токен из письма.

Без почтового сервера (`SMTP_HOST` пуст) письмо печатается в консоль Django в кодировке quoted-printable: `=3D` — это
знак `=`, а `=` в конце строки — перенос. Склейте строки ссылки без этих `=` и возьмите всё после `token=3D`.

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

Скрытие объявления (`is_active: false`, в API или в админке) отклоняет заявки, которые ждут ответа: арендаторы
получают письмо об отказе. Подтверждённые брони остаются — их владелец отменяет с причиной. Показ объявления заявки
не возвращает.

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
| `rejected` | отклонена арендодателем или объявление скрыто | — |
| `cancelled` | отменена | — |
| `expired` | арендодатель не ответил за `REQUEST_ANSWER_HOURS` часов или до дня заезда | — |
| `completed` | проживание закончилось | — |

Кто меняет статус:

| Действие | Кто | Когда |
|---|---|---|
| `confirm` | арендодатель | заявка ждёт ответа: не прошло `REQUEST_ANSWER_HOURS` часов с её отправки и день заезда |
| `reject` | арендодатель | заявка ждёт ответа |
| `cancel` | арендатор | заявка или подтверждённая бронь, не позже срока отмены |
| `cancel` | арендодатель | подтверждённая бронь до дня заезда, причина обязательна |

О новой заявке, ответе на неё и отмене вторая сторона получает письмо; об истёкшей заявке — арендатор.

Заявка ждёт ответа `REQUEST_ANSWER_HOURS` часов с отправки, но не дольше дня заезда. После этого она сразу перестаёт
занимать даты и место в лимите `MAX_PENDING_BOOKINGS`, подтвердить её нельзя (409 `booking_expired`), а статус
`expired` ей ставит `complete_bookings`.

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
| `REQUEST_ANSWER_HOURS` | сколько часов заявка ждёт ответа арендодателя | `apps/bookings/constants/` |
| `CANCELLATION_DEADLINE_DAYS` | срок отмены до заезда | `apps/bookings/constants/` |
| `REVIEW_WINDOW_DAYS` | дней на отзыв после выезда | `apps/reviews/constants/` |
| `MAX_GUESTS`, `MAX_ROOMS` | гостей и комнат в объявлении | `apps/listings/constants/` |
| `MAX_PHOTOS`, `MAX_PHOTO_SIZE_MB`, `MAX_PHOTO_PIXELS` | число и размер фото | `apps/listings/constants/` |
| `EMAIL_CONFIRMATION_HOURS` | сколько живёт ссылка подтверждения почты | `apps/users/constants/` |
| `PASSWORD_RESET_MINUTES` | сколько живёт ссылка на новый пароль | `apps/users/constants/` |
| `MAIL_ATTEMPTS`, `SEND_MAILS_LIMIT` | сколько раз пробуется письмо из очереди; сколько писем берёт один запуск `send_mails` | `apps/users/constants/` |
| `AI_RETRY_HOURS` | когда повторить перевод или ИИ-оценку, на которой модель ошиблась | `apps/common/constants/` |
| `ANON_REQUESTS_PER_MINUTE` | запросов в минуту без входа с одного адреса, ставка `anon` | `apps/common/constants/` |
| `USER_REQUESTS_PER_MINUTE` | запросов в минуту вошедшего пользователя, ставка `user` | `apps/common/constants/` |
| `ATTEMPTS_PER_MINUTE` | попыток в минуту с одного адреса, ставки `login`, `register`, `confirm_email`, `password_reset` | `apps/common/constants/` |
| `DEFAULT_THROTTLE_RATES` | запросов в минуту, ставки ниже | `config/settings.py` |

Ставки `DEFAULT_THROTTLE_RATES`: запрос сверх ставки получает 429 `throttled` и заголовок `Retry-After`.

| Ставка | Что считает |
|---|---|
| `anon` | запросы без входа с одного адреса к любому адресу API, кроме форм входа, регистрации и ссылок из писем; число — `ANON_REQUESTS_PER_MINUTE` |
| `user` | запросы вошедшего пользователя, без входа — с одного адреса; строже для гостя — `anon` |
| `login` | попытки входа с одного адреса: `auth/login/` |
| `register` | регистрации с одного адреса: `auth/register/` |
| `confirm_email` | подтверждения почты с одного адреса: `auth/confirm-email/` |
| `password_reset` | запросы нового пароля с одного адреса: `auth/password-reset/` и `auth/password-reset/confirm/` вместе |

### Просмотры

Карточку объявления открыл вошедший человек, не владелец: на пару «человек + объявление» одна строка в таблице
`listing_visits` с датами первого и последнего просмотра. `views_count`, популярные объявления и колонка в админке
считают людей, а не открытия.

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
| `auth/confirm-email/`, `auth/password-reset/`, `auth/password-reset/confirm/` | POST | `AllowAny` |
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
3. Файл для защиты: 48 запросов в 12 папках, все названия и описания по-русски. Run всей коллекции или по запросу
   сверху вниз:
   1 — аноним без токена: каталог с фильтром, сортировкой и страницей, поиск — 200, бронь — 401 с текстом ошибки,
   не 500; 2 — вход `t1`, `t2`, `l1`, `l5`; 3 — `l1` создаёт объявление; 4 — бронь `t1`: заезд вчера и через
   100 лет — 400, свободные даты — 201; 5 — те же даты у `t2` — 409, неизвестное объявление — 404, `l5`
   подтверждает чужую заявку — 403; 6 — `l1` подтверждает, поднимает цену, цена брони прежняя; 7 — отзыв `t1` о
   завершённом проживании; 8 — регистрация на занятую почту — 202; 9 — переводы: на русский 400, английский и
   немецкий 201, карточка на каждом языке; 10 — `l5` удаляет объявление с плохим отзывом и создаёт заново: отзывы на
   месте (`previous_listing`); 11 — удаление отзыва, отмена брони, удаление объявления; 12 — остальные запросы:
   здоровье сайта, профиль, списки, популярное, обновление токена, выход.
4. Папка 11 убирает за собой, поэтому запуск можно повторять. Удалить отзыв о проживании можно один раз: на
   повторном запуске 11.1 отвечает 409 `review_delete_not_allowed`, и проверка это принимает. Проживания `t1` для
   отзыва кончаются через несколько запусков — тогда новый демо-набор (`clear_demo --yes`, `seed`).

Резервный файл — все проверки прав и ограничений, на любой вопрос «а что будет, если…».
Права и ограничения проверяет коллекция `docs/postman/rental-rules.postman_collection.json`:

1. Import → впишите `base_url` (адрес сайта с `/api/v1`) и `password` в переменные коллекции.
2. Run: все проверки зелёные. Запускать можно повторно: свои объявления и брони коллекция закрывает сама,
   новых людей и отзывов повторный запуск не добавляет.
3. Папка `11 Лимиты запросов` запускается отдельно: после неё минуту нельзя войти, а без входа — ничего.

Что коллекция оставляет на сайте после первого запуска:

| Что | Почему |
|---|---|
| неподтверждённый `n1@x.xx` | регистрация; повторная заменяет ту же запись; подтвердят почту по ссылке из письма — проверка 3.10 упадёт |
| `t12@x.xx` — арендодатель без подтверждения | проверка объявлений неподтверждённого арендодателя; подтвердит его модератор — проверки 3.16, 3.19, 3.20 упадут |
| один отзыв арендатора `t2`…`t12` | отзыв после удаления окончательный: его не удалить и не исправить, поэтому следующие запуски проверяют его же |
| объявление `l5` с отзывами — заново, с новым id | проверка 8.8–8.15: удалённое объявление не прячет отзывы; новое по тому же адресу показывает их с `previous_listing: true` |

Всё это демо-данные: `clear_demo --yes` удаляет их вместе с остальными.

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
| `test_docs.py` | Swagger, таблицы «API» и «Лимиты» и коллекции Postman |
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

### Обновление базы

Новый код может принести миграции. Порядок один — на своём компьютере, на сервере и при каждой следующей выкладке:

1. Копия базы. MySQL в Docker — `docker compose run --rm backup` (на сервере — в папке проекта); SQLite — копия
   файла `db.sqlite3` в папку `backups/`.
2. Миграции. Контейнер `web` применяет их сам при каждом запуске (`docker/web/entrypoint.sh`); без Docker —
   `python manage.py migrate` или `./manage_sqlite.sh migrate`.
3. Демо-данные. Выкладка запускает `SEED_COMMAND` из `deploy/config.env` только на пустой базе; базу с данными она
   не трогает. Убрать демо-данные — `clear_demo --yes`, вернуть — `seed`.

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
| `PROXY_NETWORK` | `rental-proxy`, если на сервере уже работает общий Caddy в Docker; иначе пусто |

С `PROXY_NETWORK` выкладка создаёт сеть Docker только для `web` и Caddy и печатает, как подключить к ней Caddy, и
блок для `Caddyfile` — добавьте их на сервере сами. Общую сеть Caddy с другими контейнерами сюда не пишите: выкладка
её не примет.

Настройки своего сервера можно держать вне git: файл только с отличиями от `deploy/config.env` и переменная
`DEPLOY_CONFIG` с его именем — `DEPLOY_CONFIG=~/rental-server.config.env bash deploy/scripts/deploy.sh`. Подробно —
[deploy/README.md](deploy/README.md).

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
