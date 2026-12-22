# Daily Dispatch: Django news application

A news site where independent journalists and publishers publish articles,
editors approve them, and readers subscribe to publishers and journalists.
Approved articles are emailed to subscribers and logged to the project's own
REST endpoint. Built with Django, Django REST Framework and MariaDB.

Design notes (requirements, permissions, ERD, API table, UI plan):
[docs/design.md](docs/design.md).

## 1. Get the project

```bash
git clone https://github.com/sladevuyk7-design/news_application.git
cd news_application
```

## 2. Create a virtual environment and install packages

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows (use: source .venv/bin/activate on Mac/Linux)
python -m pip install -r requirements.txt
```

## 3. Set up MariaDB

1. Make sure MariaDB is running and note its port (default 3306).
2. As the MariaDB administrator, run `database_setup.sql` (edit the password
   in it first), for example: `mysql -u root -p < database_setup.sql`.
3. Copy `.env.example` to `.env` and fill in `DJANGO_SECRET_KEY`,
   `DB_PASSWORD` (the same password), `INTERNAL_API_KEY` and, if your MariaDB
   is not on 3306, `DB_PORT`.
   Generate a key with:
   `python -c "import secrets; print(secrets.token_urlsafe(50))"`

## 4. Create the tables and demo data

```bash
python manage.py migrate
python manage.py seed_demo          # optional demo accounts and content
python manage.py createsuperuser    # optional, for /admin/
```

`migrate` also creates the Reader, Editor and Journalist groups with their
permissions. `seed_demo` creates these accounts (password `DemoPass123!`):

| Username | Role |
|----------|------|
| demo_editor | Editor at City Chronicle |
| demo_journalist | Journalist at City Chronicle |
| demo_freelancer | Independent journalist |
| demo_reader | Reader subscribed to City Chronicle |

## 5. Run it

```bash
python manage.py runserver
```

Open http://127.0.0.1:8000/. Keep the server running while approving
articles: the approval signal POSTs to `http://127.0.0.1:8000/api/approved/`.
Emails are printed in the terminal (console backend) unless SMTP settings are
added to `.env`.

### Try the approval workflow
1. Log in as `demo_journalist` and write an article (publisher: City Chronicle).
2. Log in as `demo_editor`, open **Review queue** and click **Approve**.
3. The terminal shows the email sent to `demo_reader`, and a row appears in
   the Approved article log in `/admin/`.

Editors are created by an administrator (admin site, set **Role** = Editor
and add them to a publisher). Self-registration offers Reader and Journalist.

## 6. Run the tests

```bash
python manage.py test
```

85 tests cover roles and groups, the signal logic (email and the POST to
`/api/approved/` are mocked), token authentication, reader subscriptions,
journalist create/update/delete, editor approve/delete, newsletters, and
successful as well as failing requests. The MariaDB user needs permission to
create `test_news_db` (`database_setup.sql` grants this).

## 7. API quick start

```bash
curl -X POST http://127.0.0.1:8000/api/token/ -H "Content-Type: application/json" -d "{\"username\": \"demo_reader\", \"password\": \"DemoPass123!\"}"
curl http://127.0.0.1:8000/api/articles/subscribed/ -H "Authorization: Token YOUR_TOKEN"
```

Endpoints and permissions are listed in [docs/design.md](docs/design.md).
A Postman collection is in `postman/`.

## Project layout

```
manage.py
news_project/        settings, root URLs
news/
  models.py          User, Publisher, Article, Newsletter, ApprovedArticleLog
  groups.py          role groups and permissions
  signals.py         approval signal, subscription guard
  services.py        email and /api/approved/ helpers
  views.py, forms.py, urls.py        web interface
  serializers.py, api_views.py, api_urls.py, permissions.py   REST API
  templates/, static/
  tests.py
docs/design.md
postman/
```

## Design decisions
* Article `author` is always a journalist; an article with no publisher is
  independent. A reader subscribed to a journalist receives all of that
  journalist's approved articles; a publisher subscription covers that
  publisher's articles.
* A many-to-many field cannot hold `None`, so reader-only and journalist-only
  data is exposed through accessor methods (and the API) that return `None`
  for the wrong role, subscriptions are cleared if a user stops being a
  reader, and non-readers cannot be given subscriptions.
* Editors manage articles of publishers they edit plus independent articles.
