#!/bin/sh
pkill -f "uvicorn kb.main:app --port 8000" ; pkill -f "uvicorn app.api.main:app --port 8002" ; pkill -f "uvicorn api:app --port 8001" ; true
