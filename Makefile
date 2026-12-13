.PHONY: env-up env-shell env-down env-check schema-check all test run

CC = gcc
CFLAGS = -std=c11 -O2 -g -Wall -Wextra -Werror -pthread
APP_SOURCES = server/main.c server/errors.c server/db.c server/auth.c server/access.c server/admin.c server/manage.c server/exam.c server/blueprint.c

all: build/testing-server

build/testing-server: $(APP_SOURCES) server/app.h server/errors.h server/app-schema.sql
	mkdir -p build
	$(CC) $(CFLAGS) $(APP_SOURCES) -o $@ $$(pkg-config --cflags --libs sqlite3 libcjson libsodium) -lm

run: all
	./build/testing-server --port 5051

test: all
	xvfb-run -a python3 -m unittest discover -s tests -p 'test_*.py' -v

env-up:
	docker compose up -d dev

env-shell:
	docker compose exec dev bash

env-down:
	docker compose down

env-check:
	docker compose exec -T dev bash -lc 'gcc --version | head -1 && pkg-config --modversion sqlite3 libcjson libsodium && python3 --version'

schema-check:
	docker compose exec -T dev python3 -m unittest discover -s tests -p 'test_schema.py' -v
