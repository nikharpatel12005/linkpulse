# LinkPulse

Cloud-native URL shortener and analytics platform built with Flask, PostgreSQL, Redis, Nginx, Docker Compose, and GitHub Actions.

## Architecture
User -> Nginx -> Flask API -> PostgreSQL and Redis Cache

## Features
- Create short links with custom code
- Redirect short link to original URL
- Click analytics with total events
- Redis cache for fast redirect
- PostgreSQL persistent storage
- Health endpoint checks database and Redis
- Docker Compose multi-service deployment
- GitHub Actions CI builds image and runs health check

## Run Locally
docker compose up -d --build
curl http://localhost:8080/health
Open http://localhost:8080

## API
- POST /api/shorten create short link
- GET /api/links recent links
- GET /api/stats/<code> analytics
- GET /<code> redirect
- GET /health health check

## Tech Stack
Python, Flask, Gunicorn, PostgreSQL, Redis, Nginx, Docker, Docker Compose, GitHub Actions, Render.
