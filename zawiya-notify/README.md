# Zawiya announcements by email

Watches the Zawiya Notices and Broadcasts rooms and emails new posts to people who signed up. Python only, nothing to install.

## Set up

1. Point your domain at a small server with Docker.
2. Copy `.env.example` to `.env` and fill it in.
3. Sign in to Matrix once: `docker compose run --rm app python app.py login`, then open the link it prints.
4. Start it: `docker compose up -d --build`

It starts from the moment you launch, so old posts aren't sent.

## Good to know

- It waits until the rooms are quiet for 5 minutes, then sends everything as one email. Edits and deletes made in that time are picked up. Later ones aren't.
- If it can't read the rooms for 30 minutes, it emails `ADMIN_EMAIL`. Point an uptime monitor at `/health` too, in case the server itself goes down.
- Everything is stored in `data/`. Back it up, and keep it private since it holds the subscriber list and the Matrix login.
