.PHONY: env-up env-shell env-down env-check schema-check all test run

CC = gcc
CFLAGS = -std=c11 -O2 -g -Wall -Wextra -Werror -pthread
CPPFLAGS += -Iserver/shared -Iserver/features
APP_SOURCES = server/main.c $(wildcard server/features/*/*.c)
SHARED_OBJECTS = $(patsubst server/shared/%.c,build/shared/%.o,$(wildcard server/shared/*.c))
HEADERS = $(wildcard server/shared/*.h server/features/*.h)
PKG_FLAGS = $(shell pkg-config --cflags sqlite3 libcjson libsodium)
LDLIBS = $(shell pkg-config --libs sqlite3 libcjson libsodium) -lm

all: build/testing-server

build/shared/%.o: server/shared/%.c $(HEADERS) Makefile
	mkdir -p build/shared
	$(CC) $(CPPFLAGS) $(CFLAGS) $(PKG_FLAGS) -c $< -o $@

build/libshared.a: $(SHARED_OBJECTS)
	$(AR) rcs $@ $^

build/testing-server: $(APP_SOURCES) $(HEADERS) build/libshared.a server/app-schema.sql Makefile
	$(CC) $(CPPFLAGS) $(CFLAGS) $(PKG_FLAGS) $(APP_SOURCES) build/libshared.a -o $@ $(LDLIBS)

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
