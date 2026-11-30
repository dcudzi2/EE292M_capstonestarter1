# Every command runs inside the container, through docker compose.
# Recipes are kept to plain commands so they work whether make uses
# sh (macOS, Linux, Git Bash) or cmd.exe (Windows PowerShell).

-include .env
export

APP_PORT ?= 8000

# Name the compose project after this directory (lowercase, as compose
# requires), so two checkouts never share containers or images.
lc = $(subst A,a,$(subst B,b,$(subst C,c,$(subst D,d,$(subst E,e,$(subst F,f,$(subst G,g,$(subst H,h,$(subst I,i,$(subst J,j,$(subst K,k,$(subst L,l,$(subst M,m,$(subst N,n,$(subst O,o,$(subst P,p,$(subst Q,q,$(subst R,r,$(subst S,s,$(subst T,t,$(subst U,u,$(subst V,v,$(subst W,w,$(subst X,x,$(subst Y,y,$(subst Z,z,$(1)))))))))))))))))))))))))))
COMPOSE_PROJECT_NAME := $(call lc,$(lastword $(notdir $(CURDIR))))

# Run the container as the host user. Docker Desktop on Windows maps file
# ownership itself, so a fixed ID is used there.
ifeq ($(OS),Windows_NT)
HOST_UID := 1000
HOST_GID := 1000
else
HOST_UID := $(shell id -u)
HOST_GID := $(shell id -g)
endif

export COMPOSE_PROJECT_NAME HOST_UID HOST_GID APP_PORT

COMPOSE = docker compose -f docker/compose.yaml
RUN = $(COMPOSE) run --rm --no-deps app

.DEFAULT_GOAL := help
.PHONY: help build up down verify clean test lint fmt smoke logs shell iv lock

help: ## List the targets
	@echo Everyday:
	@echo   make build    build the image with everything the app needs
	@echo   make up       start the app at http://127.0.0.1:$(APP_PORT)
	@echo   make down     stop the app
	@echo   make verify   lint, test and smoke-test everything
	@echo   make clean    remove the containers and images of this project
	@echo While developing:
	@echo   make test     run the tests
	@echo   make lint     check the code, changing nothing
	@echo   make fmt      rewrite the code into the standard format
	@echo   make smoke    start the app, check a real API result, stop it
	@echo   make logs     follow the app output
	@echo   make shell    open a shell inside the container
	@echo   make iv FILE=data/local/sweep.csv FIT=3.6:4.1 NMIN=2 TEMP_C=22   print V_T and min n of one CSV
	@echo Only when dependencies change:
	@echo   make lock     record exact versions in docker/uv.lock and docker/package-lock.json

build:
	$(COMPOSE) build app

up: build
	$(COMPOSE) up -d app
	@echo The app is running. Open http://127.0.0.1:$(APP_PORT) in your browser.

down:
	$(COMPOSE) down

verify: lint test smoke
	@echo verify: all checks passed.

clean:
	$(COMPOSE) --profile tools down --rmi local --volumes --remove-orphans

test: build
	$(RUN) pytest

lint: build
	$(RUN) ruff check .
	$(RUN) ruff format --check .

fmt: build
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

smoke: build
	$(COMPOSE) up -d app
	$(COMPOSE) exec -T app python tests/smoke.py || ($(COMPOSE) down && exit 1)
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f app

shell: build
	$(RUN) bash

iv: build
	$(RUN) python -m app.iv_report "$(FILE)" "$(FIT)" "$(NMIN)" "$(TEMP_C)"

lock:
	$(COMPOSE) --profile tools run --rm --build lock
	$(COMPOSE) --profile tools run --rm --build lock-npm
