#!/usr/bin/env bash
# Обновление кода на сервере: git pull + пересборка/перезапуск контейнера.
set -e
cd /srv/musicsync/app
git pull
docker compose up -d --build
