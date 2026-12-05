# Ethiconsortia

Ethiconsortia is a web application for school communities.

## Repository layout

- `web/` — static browser application (sign-in, registration, password recovery, rooms, chat, attachments, emoji picker, and profile UI).
- `server/` — FastAPI application, PostgreSQL access, API routes, schema migrations, and backend tests.
- `vercel.json` — deploys the static frontend from `web/` and forwards `/api/*` requests to the Render API service.

The former desktop/Tk application and its MySQL setup are no longer part of this repository.

## Run the API locally

1. Create a virtual environment.
2. Install backend dependencies:

   ```bash
   cd server
   python -m pip install -r requirements.txt
   ```

3. Configure the environment variables in `server/.env`. At minimum, set `DATABASE_URL` to a PostgreSQL connection string. Configure mail and Supabase Storage variables when using password recovery, profile photos, or chat attachments.
4. Start the API:

   ```bash
   uvicorn app.main:app --reload --port 8000
   ```

The API applies pending SQL files in `server/migrations/` during startup and serves the `web/` directory as static content.

## Run backend tests

From the `server/` directory:

```bash
python -m unittest discover -s tests
```

Tests that exercise database-backed behavior may require a PostgreSQL test database and the corresponding environment variables.

## Deployment

- **Frontend:** Vercel, with the project root/output configured by `vercel.json` (`web/`).
- **API:** Render, running the FastAPI application from `server/app/main.py`.
- **Database and file storage:** PostgreSQL and Supabase Storage, configured through server environment variables.

Never commit `.env` files, database credentials, or Supabase service-role keys.
