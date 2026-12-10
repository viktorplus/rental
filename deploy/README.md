# Деплой одним кликом (AWS EC2 или свой сервер + Docker)

Короткая памятка: что запустить и что делает каждый файл.

Двойной клик — и проект (папка над `deploy/`, `APP_DIR=..`) работает на сервере в AWS: Terraform создаёт сервер,
последний коммит уходит по SSH, `.env` с паролями создаётся на самом сервере, `docker compose up -d --build`
поднимает MySQL и приложение, пустая база наполняется `seed`, шесть таймеров запускают команды проекта: раз в час
`complete_bookings` и `translate_listings`, раз в сутки `geocode_addresses`, `rate_listings` и `flushexpiredtokens`,
каждые 10 минут `send_mails`.

| Файл | Что делает |
|---|---|
| `deploy.cmd` | первый раз — создаёт сервер и разворачивает проект; повторно — заливает последний коммит, база и `.env` сохраняются (в `.env` без строки `WEB_BIND` дописывается `WEB_BIND=0.0.0.0`) |
| `stop.cmd` | останавливает сервер: почасовая оплата EC2 прекращается, база и `.env` остаются на диске |
| `start.cmd` | запускает остановленный сервер, обновляет `ALLOWED_HOSTS` под его IP, проверяет ответ |
| `destroy.cmd` | удаляет всё созданное в AWS — у работающего и у остановленного сервера: сервер (вместе с базой), Elastic IP, группу безопасности, ключевую пару; затем — локальное состояние |
| `ssh.cmd` | терминал на сервере; проект — в `~/app` |
| `autoupdate.cmd` | один раз: сервер забирает ветку `deploy` с GitHub своим ключом только для чтения и пересобирает контейнеры |
| `config.env` | куда выкладывать (`TARGET`), домен (`SITE_DOMAIN`), регион, тип сервера, имя, Elastic IP, папка проекта здесь и на сервере (`APP_HOME`), пользователь сервера, что проверить и чем наполнить базу |
| `scripts/` | сами сценарии (Git Bash); `server_*.sh` выполняются на сервере |
| `terraform/` | описание сервера: `main.tf`, первый запуск `user_data.sh`, версия провайдера `.terraform.lock.hcl` |

## Что нужно один раз

1. Git for Windows (Git Bash), AWS CLI v2, Terraform (`winget install Hashicorp.Terraform`).
2. `aws configure` — ключ IAM-пользователя с правами на EC2. Ключ хранится в `~/.aws/credentials`,
   в проект и в git он не попадает.
3. В регионе — VPC по умолчанию (есть в каждом аккаунте, если её не удаляли).

## Как пользоваться

1. Закоммитьте проект: на сервер уходит **последний коммит** (`git archive HEAD`), незакоммиченное — нет.
   Папка `deploy/` в архив не попадает (`deploy export-ignore` в `.gitattributes` проекта).
2. Двойной клик по `deploy.cmd`, ответ `y` на вопрос «Create the server?». Первый раз — 5–8 минут.
3. В конце скрипт печатает адреса и открывает Swagger: `http://<IP>/api/v1/docs/`. Сайт (клиент из `client/`) —
   `http://<IP>/`.
   Адреса сохраняются в `.state/info.txt`; `base_url` для Postman — `http://<IP>/api/v1`.
4. На время перерыва — `stop.cmd`, продолжить — `start.cmd`. Совсем не нужен — `destroy.cmd`, ответ `y`.

Ошибка Terraform не прячется: весь вывод — в `.state/terraform.log`, при ошибке скрипт печатает конец лога и
останавливается.

## Автообновление

Когда проект лежит на GitHub и проверки двигают ветку `deploy` (`.github/workflows/ci.yml`):

1. `autoupdate.cmd` — на сервере создаётся ключ ed25519, ключ `github.com` сверяется с опубликованным отпечатком,
   скрипт печатает публичный ключ.
2. GitHub → Settings → Deploy keys → Add deploy key; «Allow write access» не ставить. Ответ `y`.
3. `~/app` становится клоном ветки `deploy` (`.env` сохраняется), таймер `app-autoupdate` проверяет её раз в минуту.

После этого `deploy.cmd` код не заливает — обновление идёт через push в `main` (`develop` сервер не
трогает). Журнал: `journalctl -u app-autoupdate`.
После `destroy.cmd` удалите Deploy key на GitHub.

## IP-адрес и деньги

- `ELASTIC_IP=yes` (по умолчанию) — адрес постоянный, пока сервер не удалён `destroy.cmd`.
- `ELASTIC_IP=no` — после `stop.cmd` и `start.cmd` адрес **новый**.

| Состояние | За что платите (порядок цен, Франкфурт; точные — на странице цен AWS) |
|---|---|
| работает | часы сервера (`t3.small` ~$0.02–0.03/ч) + публичный IPv4 ($0.005/ч, с Elastic IP столько же) + диск |
| остановлен | диск (gp3 ~$0.10 за ГБ в месяц: 20 ГБ ≈ $2/мес) + Elastic IP, если включён ($0.005/ч ≈ $3.6/мес) |
| удалён | ничего |

Вход демо-пользователями из `seed` (`l1@x.xx`, `t1@x.xx`, …): пароль сгенерирован на
сервере — `ssh.cmd`, затем `grep SEED_USER_PASSWORD app/.env`.

## Команды на сервере

`ssh.cmd`, затем `cd app`. Эти команды меняют данные, не код:

- `docker compose exec web python manage.py createsuperuser` — админ для `/admin/`
- `docker compose exec web python manage.py complete_bookings` — то же, что делает таймер раз в час
- `docker compose ps`, `docker compose logs web`, `docker compose restart web`
- `systemctl list-timers complete-bookings`, `journalctl -u complete-bookings` — расписание и его журнал
- `docker compose exec web python manage.py translate_listings`, `rate_listings` — переводы объявлений и ИИ-рейтинг,
  то же, что делают их таймеры; `GEMINI_API_KEY` в `.env` пустой — команды ничего не отправляют
- `docker compose exec web python manage.py geocode_addresses` — то же, что делает таймер раз в сутки: координаты
  адресов, которым их не нашли при сохранении; `NOMINATIM_USER_AGENT` в `.env` пустой — команда ничего не отправляет
  (впишите его в `~/app/.env`, затем `docker compose up -d web`)
- `systemctl list-timers`, `journalctl -u geocode-addresses` — расписание всех таймеров и журнал одного
- новый таймер на работающем сервере ставит повторная выкладка: таймеры описаны в `scripts/server_schedule.sh`,
  их ставит `deploy.cmd`; после `autoupdate.cmd` тоже — `git push` код обновляет, таймеры нет

`migrate` вручную не нужен: контейнер `web` применяет миграции сам при каждом запуске. `seed --clear` на сервере
запрещён (`DEBUG=False`).

**Нельзя на сервере** — разойдётся с репозиторием: `makemigrations`, правка файлов в `~/app`, `pip install` в
контейнере. Всё это — у себя, коммит, затем до автообновления — `deploy.cmd`, после `autoupdate.cmd` — `git push`.

## Домен и свой сервер

- `SITE_DOMAIN=rental.example.com` — HTTPS через Caddy; сначала запись DNS типа A на IP сервера, затем `deploy.cmd`.
- `TARGET=ssh` — готовый сервер с Docker: `SSH_TARGET`, `APP_HOME` и, если сайты на нём уже обслуживает общий Caddy,
  `PROXY_NETWORK`. AWS CLI и Terraform не нужны; `start.cmd`, `stop.cmd`, `destroy.cmd` не работают. Параметры —
  `README.md` проекта, раздел «Свой сервер вместо AWS».
- `PROXY_NETWORK=rental-proxy` — сеть Docker только для `web` и общего Caddy. Её нет — выкладка создаёт её сама и
  печатает, как подключить Caddy: `docker network connect rental-proxy <контейнер Caddy>` (другие сети Caddy
  остаются), затем блок для `Caddyfile`. Общую сеть Caddy с другими контейнерами сюда не пишите: любой контейнер в
  ней ходит в `web` мимо Caddy и обходит лимит входа; `scripts/server_check.sh` такую сеть не примет. Сайт уже
  стоит в общей сети — впишите `rental-proxy` и запустите выкладку: `web` пересоздаётся только в новой сети.

### Свой сервер: настройки вне git

В `config.env` в git остаётся `TARGET=aws`. Настройки своего сервера держите в файле вне репозитория — в нём
только то, что отличается от `config.env`, например `C:\Users\<вы>\rental-server.config.env`:

```
TARGET=ssh
SSH_TARGET=<Host из ~/.ssh/config>
SITE_DOMAIN=<домен сайта>
PROXY_NETWORK=rental-proxy
APP_HOME=/opt/rental
```

Выкладка этими настройками — из корня проекта в Git Bash, переменная `DEPLOY_CONFIG` называет файл:

```
DEPLOY_CONFIG=~/rental-server.config.env bash deploy/scripts/deploy.sh
```

Файл читается поверх `config.env` и действует на все сценарии (`deploy.sh`, `ssh.sh`, `autoupdate.sh`); первой
строкой они печатают, чьи настройки взяли. Адрес сервера и домен в репозиторий не попадают; `deploy.cmd` без
переменной выкладывает по `config.env`, то есть в AWS.

### Настройки для нового сервера: почта, ИИ, пароль демо-пользователей

Новый сервер получает `.env` из `.env.example`: почта, ключ Gemini и `NOMINATIM_USER_AGENT` пустые, пароль
демо-пользователей свой. `ENV_FROM` — откуда взять ключи `ENV_KEYS` (настройки почты, `GEMINI_API_KEY`,
`NOMINATIM_USER_AGENT`, `SEED_USER_PASSWORD`) до запуска контейнеров:

- файл на этом компьютере вне репозитория, строки `КЛЮЧ=значение`, например `C:/Users/<вы>/rental-secrets.env`:
  выкладка не зависит от других серверов;
- `<Host из ~/.ssh/config>:<его .env>` — ключи с другого сервера, он должен отвечать по ssh.

Значения идут на сервер по ssh и нигде не печатаются; выкладка пишет только имена: `set`, `replaced` или
`the same`. Пустой ключ не переносится. `ENV_FROM` — в файл `DEPLOY_CONFIG`, не в `config.env`. Пароль переносится
до первого `seed`: позже он меняет только `.env`, а пароли в базе — `seed` после `clear_demo --yes`.

Письма на демо-адреса (`@x.xx`) сайт не отправляет: только пишет в журнал `docker compose logs web`.

## Что создаётся в AWS

- сервер EC2 Amazon Linux 2023 (`INSTANCE_TYPE`, диск `VOLUME_SIZE` ГБ, шифрованный), тег `Name = NAME`;
- группа безопасности `NAME`: порт 22 — только с вашего IP, порт 80 (с доменом и 443) — всем;
- Elastic IP с тегом `Name = NAME` — если `ELASTIC_IP=yes`;
- ключевая пара `NAME`; закрытый ключ — в `.state/NAME.pem` (в `.gitignore`).

## Если что-то пошло не так

- **Сменился ваш IP** — SSH не пускает. Поправьте `ssh_allowed_cidr` в `terraform/terraform.tfvars` и запустите
  `deploy.cmd` снова.
- **Сервер не ответил 200** — `ssh.cmd`, затем `cd app && docker compose ps` и `docker compose logs web`.
- **Docker не установился** — `ssh.cmd`, затем `sudo tail -50 /var/log/user-data.log`.
- **Удалили `.state` или `terraform.tfstate` до `destroy.cmd`** — Terraform больше не знает о сервере: удалите
  сервер, Elastic IP, группу и ключевую пару с именем `NAME` в консоли EC2 вручную.
- **HTTPS нет**: без домена пароль и токены идут по сети открытым текстом. Домен — `SITE_DOMAIN` в `config.env`.
- **Домен есть, а `https://` не отвечает** — `ssh.cmd`, затем `cd app && docker compose logs caddy`: видно, почему
  Let's Encrypt не дал сертификат (чаще всего запись DNS ведёт не на этот сервер).
