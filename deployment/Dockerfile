FROM ubuntu:24.04 AS build

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc make pkg-config libcjson-dev libsqlite3-dev libsodium-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY Makefile ./
COPY server/ ./server/
RUN make all CFLAGS='-std=c11 -O2 -Wall -Wextra -Werror -pthread' \
    && strip build/testing-server

FROM ubuntu:24.04 AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_DATA_DIR=/var/lib/online-testing-app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 libcjson1 libsqlite3-0 libsodium23 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /var/lib/online-testing-app \
    && chown 10001:10001 /var/lib/online-testing-app

WORKDIR /app
COPY --from=build /src/build/testing-server ./build/testing-server
COPY server/app-schema.sql ./server/app-schema.sql
COPY tools/healthcheck.py tools/generate_demo_data.py tools/demo_questions.py tools/demo_scenarios.py tools/demo_bank.json ./tools/

USER 10001:10001
CMD ["./build/testing-server", "--port", "5051"]
