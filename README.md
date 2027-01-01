# BIOTech Connect

The mentoring platform for **BIOTech Futures**. School students work in teams with a mentor, enter the yearly challenge, and get their results here. Mentors, supervisors, support staff and admins use the same site.

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE.md)

- [What it does](#what-it-does)
- [What's in this repo](#whats-in-this-repo)
- [Tech stack](#tech-stack)
- [Services](#services)
- [Run it locally](#run-it-locally)
- [Tests](#tests)
- [Making a change](#making-a-change)
- [Deployment](#deployment)
- [Scheduled jobs](#scheduled-jobs)
- [More documentation](#more-documentation)

## What it does

| Area | What people do there |
|---|---|
| Registration | Students, mentors and supervisors register, confirming their email with a code. Guardians give consent through an emailed link. |
| Groups | Teams of students with a mentor, formed by hand or by the matching tools. Each has chat, tasks, a plan and online meetings with shared notes. |
| Submissions | Teams draft and submit their entry: answers, poster, report and prototype. Finalists also submit slides. |
| Grading and results | Markers score entries. Admins release marks and certificates and send the results emails. |
| Events, announcements, resources | Published by admins to everyone, or to chosen roles and groups. |
| Support | Anyone signed in can raise an enquiry. Support staff answer from a shared queue. |
| Admin and Management | Users, groups, matching, system emails and logs, and the dates and settings that run each year's challenge. |

## What's in this repo

| Folder | What it is |
|---|---|
| `backend/` | The API (Django). |
| `frontend/` | The website for every role, including admins (Vue). |
| `docs/` | Planning documents for group plans. |
| `.github/workflows/` | Tests, deployment and scheduled jobs. |
| `adminweb/` | **Will be removed.** Don't use it or add to it. |

Inside `backend/`, each feature is an app under `apps/`, the settings are in `config/`, and all tests are in `tests/`.

## Tech stack

| Part | Built with |
|---|---|
| Backend | Python 3.12, Django 5.2, Django REST Framework |
| Live chat, shared editing and meeting notes | Django Channels (WebSockets), Yjs in the browser with pycrdt on the server |
| Database | PostgreSQL (version 16 for local setup and tests) |
| Cache and live messages between servers | Redis |
| Sign-in | Django session cookies, with a password, an emailed code or an emailed link |
| Frontend | Vue 3, TypeScript, Vite, Pinia, Vue Router |
| Editors | TipTap (rich text and emails), CodeMirror (meeting notes) |
| Spreadsheets, documents and PDFs | openpyxl, python-docx, fpdf2, pypdf |
| Tests | Django's test runner, Vitest, Playwright |

Exact versions are in [`backend/requirements.txt`](backend/requirements.txt) and [`frontend/package.json`](frontend/package.json).

## Services

The code is set up to use these on the live site. The optional ones stay off until their key is set. You don't need any accounts or keys to run it locally.

| Service | Used for | Without it |
|---|---|---|
| Azure App Service | Runs the backend | Required |
| Azure Static Web Apps | Hosts the frontend | Required |
| Azure Database for PostgreSQL | Stores the data | Required |
| Azure Blob Storage | Uploads: posters, reports, prototypes, slides, chat files, resources, profile photos | Required. Locally, files are saved on your computer |
| Azure Cache for Redis | Chat, shared editing and rate limits across server processes | Only works properly with one process, as it runs locally |
| Hostinger email | Sends all emails, from `info@`, `connect@` and `support@biotechfutures.org` | Required. Locally, emails are saved to a folder |
| Hostinger Mail API | Finds emails that bounced | Optional: bounces aren't detected |
| QuickEmailVerification | Checks that email addresses exist | Optional: addresses aren't checked |
| OpenAI Moderation | Screens chat messages | Optional: messages aren't screened by AI |
| GitHub Actions | Tests, deployment and three scheduled jobs | Required |
| cdnjs | Loads the Font Awesome icons | Icons don't show, including locally when offline |

## Run it locally

You need:

- Python 3.12
- Node.js 20.19 or later in version 20, or 22.12 up to 24
- Docker, for the database (or your own PostgreSQL)

### 1. Database

From the top of the repo:

```bash
docker compose -f docker-compose.dev.yml up -d
```

This starts PostgreSQL 16 on `localhost:5433`.

### 2. Backend

Create `backend/.env` with:

```ini
DEBUG=true
DB_NAME=biotech_dev
DB_USER=biotech
DB_PASSWORD=biotech
DB_HOST=127.0.0.1
DB_PORT=5433
```

Don't copy `backend/.env.example` as it is: its `${...}` values are placeholders. Use it to look up the other settings.

Install the packages, then choose the local settings. Do the last line in every new terminal.

Windows (PowerShell):

```powershell
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
$env:DJANGO_SETTINGS_MODULE = "config.settings_local"
```

macOS or Linux:

```bash
cd backend
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
export DJANGO_SETTINGS_MODULE=config.settings_local
```

Then create the tables, add demo data and start the server:

```bash
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

`seed_demo` makes an account for each role and prints their emails and password. Without `config.settings_local`, Django loads the production settings and stops with an error about Azure storage.

### 3. Frontend

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173> and sign in with a demo account. The site expects the backend at `http://localhost:8000`. To change that, set `VITE_API_BASE_URL` in `frontend/.env`.

### Good to know

- **Emails aren't sent locally.** Each one is saved as a file in `backend/sent_emails/`, which is where to find sign-in codes.
- **Uploads** are saved in `backend/media/`.
- **API docs** are at <http://localhost:8000/api/docs/>. They only exist when `DEBUG` is on.
- **More data:** `python manage.py seed_dummy_data --yes` adds about 300 users, for trying long lists and bulk actions.
- **Admin accounts:** use the demo admin. An account made with `createsuperuser` can't use the site's admin pages until it also has an `AdminScope` row.
- **Leave `REDIS_URL` out of your `.env`.** One server process works without it, and some tests clear the Redis it points to.

## Tests

Backend, from `backend/`. This uses a temporary in-memory database, so nothing needs to be running:

```bash
python manage.py test tests --settings=config.settings_test

# One app only
python manage.py test tests.apps.submissions --settings=config.settings_test
```

Frontend, from `frontend/`:

```bash
npm run type-check
npm run test:unit -- --run
```

The browser tests need both servers running first. See [frontend/e2e/README.md](frontend/e2e/README.md).

## Making a change

1. Branch from `main`.
2. Make the change and add tests. Backend tests go in `backend/tests/`; GitHub doesn't run them anywhere else. Frontend tests go in a `__tests__` folder beside the code.
3. If you changed a model, run `python manage.py makemigrations` and commit the new file.
4. Open a pull request to `main`.

GitHub checks only the sides you changed:

- **Backend:** all tests on PostgreSQL, run three times: today, about a year ahead, and just after New Year. Test coverage must be at least 60%. It also checks that no migration is missing and that all of them apply to an empty database.
- **Frontend:** unit tests, type check and build.

To run the type check before each commit too, turn on the repo's Git hook once:

```bash
git config core.hooksPath .husky
```

## Deployment

**Merging to `main` deploys to the live site.** [`main_biotechbe.yml`](.github/workflows/main_biotechbe.yml) deploys only the sides that changed, and only if every check passes. If a change touches both, either both deploy or neither does.

| Part | Runs on |
|---|---|
| Backend, `api.biotechfutures.org` | Azure App Service |
| Frontend | Azure Static Web Apps |

The backend's settings are environment variables on the App Service. They are explained in [`backend/.env.example`](backend/.env.example) and [`backend/config/settings.py`](backend/config/settings.py). Never commit real values. These matter most:

| Setting | Why |
|---|---|
| `DJANGO_SECRET_KEY` | Must be set, private and stable. Changing it breaks links already emailed. |
| `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS` | Which addresses may use the API. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | The database. |
| `FRONTEND_BASE_URL`, `BACKEND_URL` | Used in emailed links. The backend won't start without them. |
| Azure storage credentials | Where uploads go. The backend won't start without them. |
| `REDIS_URL` | Needed for chat, shared editing and rate limits to work across more than one server process. |
| `EMAIL_HOST` and the other `EMAIL_` settings | Sending email. |
| `SCHEDULER_ENABLED` | Set to `true`, or most scheduled jobs don't run. |
| `EMAIL_JOBS_TOKEN`, `AI_SCREENING_TRIGGER_TOKEN` | Let GitHub start jobs. Each must match the GitHub secret of the same name. |

## Scheduled jobs

Most run inside the backend, from [`apps/management/scheduler.py`](backend/apps/management/scheduler.py). They need `SCHEDULER_ENABLED=true`, and Always On in Azure so the backend doesn't go to sleep.

| How often | Jobs |
|---|---|
| Every 10 minutes | Check for bounced emails; send emails that are waiting |
| Every 15 minutes | Unread messages digest |
| Hourly | Submit finished drafts after the deadline; event reminders |
| Daily | Submission, guardian details and guardian consent reminders; supervisor registration updates |

GitHub Actions runs three more: the AI message screening catch-up (twice an hour), the count of open support enquiries (9am Sydney time) and deleting old system logs (daily). The other job workflows are only for starting a job by hand.

## More documentation

| Topic | Where |
|---|---|
| Support tickets | [backend](backend/apps/tickets/AGENTS.md), [frontend](frontend/src/components/admin/tickets/AGENTS.md) |
| AI message screening | [backend/apps/chat/AGENTS.md](backend/apps/chat/AGENTS.md) |
| Group meetings | [backend/apps/meetings/AGENTS.md](backend/apps/meetings/AGENTS.md) |
| Management pages | [backend/apps/management/README.md](backend/apps/management/README.md) |
| Group plans | [backend/apps/plans/README.md](backend/apps/plans/README.md), [docs/](docs/) |
| Registration | [backend/REGISTRATION.md](backend/REGISTRATION.md) (parts are out of date; where it differs, trust the code) |

## License

Apache License 2.0. See [LICENSE.md](LICENSE.md) and [NOTICE](NOTICE).
