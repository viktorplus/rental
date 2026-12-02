# The app image: Django under gunicorn. Two stages:
#   build - a compiler and the MySQL client headers build wheels from requirements.txt;
#   the final image - Python, the MySQL client library and the ready wheels, without the compiler.
# No secrets inside: .env is not copied (.dockerignore), the variables come from docker-compose.yml.

FROM python:3.14-slim AS build
# mysqlclient is built from source on Linux: it needs gcc, the MySQL client headers and pkg-config
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential default-libmysqlclient-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt


FROM python:3.14-slim
# No .pyc files next to the code; log lines go out at once, without a buffer
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
# The MySQL client library mysqlclient was built against (headers and compiler stayed in the build stage)
RUN apt-get update \
    && apt-get install -y --no-install-recommends libmariadb3 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/* && rm -rf /wheels

# The process does not run as root: a hole in the app gives no admin rights inside the container
RUN useradd --create-home --uid 1000 app
WORKDIR /app
# The code belongs to root and the app user only reads it: a broken process cannot rewrite code or settings
COPY . .

# Static files of the admin and DRF go to staticfiles/, WhiteNoise serves them from there. settings.py does not
# load without SECRET_KEY, so this one command gets a placeholder: it is not a real key and stays out of the image.
# settings.py creates logs/ on load (here as root): logs/ is handed to app, the process writes there.
RUN SECRET_KEY=collectstatic-only python manage.py collectstatic --noinput \
    && chown -R app:app logs
# media/ keeps the uploaded photos (the media_files volume): it is created here and handed to app, a new empty
# volume takes this owner, and the process can write photos to it.
RUN mkdir media && chown app:app media
USER app

EXPOSE 8000
# Migrations, then gunicorn: docker/web/entrypoint.sh
CMD ["sh", "docker/web/entrypoint.sh"]
