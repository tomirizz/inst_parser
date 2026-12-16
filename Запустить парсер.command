#!/bin/bash
# Двойной клик в Finder: ставит зависимости (один раз), запускает сервер и открывает браузер.
cd "$(dirname "$0")"
python3 -m pip install -q -r requirements.txt
( sleep 2; open "http://127.0.0.1:8765" ) &
python3 -m app.server
