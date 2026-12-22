# Design document: Daily Dispatch news application

## 1. Requirements

### Functional requirements
| ID | Requirement |
|----|-------------|
| F1 | Users register (reader or journalist) and log in; editors are created by an administrator. |
| F2 | Each user has one role; the user is automatically placed in the matching group (Reader, Editor, Journalist). |
| F3 | Readers can view approved articles and newsletters and subscribe to publishers and journalists. |
| F4 | Journalists can create, view, update and delete their own articles and newsletters. |
| F5 | Editors can view, update and delete articles and newsletters, and approve articles. |
| F6 | An article is either independent (no publisher) or belongs to a publisher the journalist works for. |
| F7 | A publisher has many editors and many journalists. |
| F8 | On approval, subscribers are emailed and the article is POSTed to the project's own `/api/approved/` endpoint (Django signals). |
| F9 | A token-authenticated REST API exposes articles, newsletters and publishers with role-based access. |
| F10 | Reader fields (subscriptions) are `None` for journalists/editors; journalist fields (independent articles/newsletters) are `None` for readers. |

### Non-functional requirements
| ID | Requirement |
|----|-------------|
| N1 | Security: passwords hashed, CSRF protection, secrets in `.env`, deny-by-default permissions, API tokens. |
| N2 | Access control enforced on the server for every view and API action, never only in the UI. |
| N3 | Data integrity: normalised MariaDB schema with foreign keys. |
| N4 | Maintainability: PEP 8, docstrings, small single-purpose functions, services module for side effects. |
| N5 | Reliability: a failed email or API call is logged and never blocks an approval. |
| N6 | Testability: automated unit tests for models, signals, API and views, with the network and email mocked. |
| N7 | Usability: responsive layout, role-specific menu, clear success/error messages. |

## 2. Roles and permissions

| Permission | Reader | Journalist | Editor |
|------------|:------:|:----------:|:------:|
| view article / newsletter | yes | yes | yes |
| add article / newsletter | no | yes | no |
| change article / newsletter | no | own | yes (own publishers + independent) |
| delete article / newsletter | no | own | yes (own publishers + independent) |
| approve article | no | no | yes |
| subscribe | yes | no | no |

Permissions are Django model permissions attached to the three groups. The
custom `news.approve_article` permission is held by the Editor group only.
Object-level rules (own articles, editor scope) live in
`Article.is_manageable_by` and `Article.objects.visible_to`.

## 3. Normalised database design

```mermaid
erDiagram
    USER ||--o{ ARTICLE : writes
    USER ||--o{ NEWSLETTER : creates
    USER }o--o{ PUBLISHER : "subscribes (readers)"
    USER }o--o{ USER : "subscribes to journalist (readers)"
    PUBLISHER }o--o{ USER : "editors"
    PUBLISHER }o--o{ USER : "journalists"
    PUBLISHER |o--o{ ARTICLE : publishes
    NEWSLETTER }o--o{ ARTICLE : contains
    USER |o--o{ ARTICLE : "approved_by"
    ARTICLE |o--o{ APPROVED_ARTICLE_LOG : "logged as"
```

* **User**: id, username, email, password, role.
* **Publisher**: id, name (unique), description.
* **Article**: id, title, content, author (FK User), publisher (FK, nullable),
  created_at, approved, approved_by (FK User, nullable), approved_at.
* **Newsletter**: id, title, description, created_at, author (FK User).
* **Join tables** (many-to-many): user-publisher subscriptions,
  user-journalist subscriptions, publisher-editors, publisher-journalists,
  newsletter-articles.
* **ApprovedArticleLog**: records each POST received at `/api/approved/`.

Normalisation: no repeating groups (many-to-many tables instead of lists),
every non-key column depends on its table's key only (author and publisher
details are referenced by id, not copied), and no derived data is stored.

## 4. Approval workflow (Option 1: signals)

```mermaid
sequenceDiagram
    participant J as Journalist
    participant E as Editor
    participant S as Django app
    participant R as Subscribers
    participant A as /api/approved/
    J->>S: Submit article (approved = False)
    E->>S: Approve (web or API)
    S->>S: article.save() with approved = True
    S->>S: pre_save remembers old state, post_save sees False to True
    S->>R: send_mass_mail to subscribed readers
    S->>A: requests.post with X-API-Key header
    A->>A: validate and store ApprovedArticleLog
```

Notifications fire only on the False to True change, so editing an approved
article never re-sends emails. Journalist edits reset `approved` to False so
changes are always reviewed.

## 5. REST API

| Method and path | Who | Purpose |
|-----------------|-----|---------|
| POST `/api/token/` | anyone | Exchange username/password for a token |
| GET `/api/me/` | any user | Own profile (role-specific fields are null when unused) |
| GET `/api/articles/` | any user | Approved articles |
| GET `/api/articles/subscribed/` | readers | Approved articles from subscriptions only |
| GET `/api/articles/<id>/` | any user | One article (pending only for author/editor in scope) |
| POST `/api/articles/` | journalists | Create article (starts unapproved) |
| PUT `/api/articles/<id>/` | journalist (own), editor | Update; only editors can set `approved` |
| POST `/api/articles/<id>/approve/` | editors | Approve (fires the signal logic) |
| DELETE `/api/articles/<id>/` | journalist (own), editor | Delete |
| GET/POST/PUT/DELETE `/api/newsletters/` | see permissions table | Newsletters |
| GET `/api/publishers/` | any user | Publishers with staff |
| POST `/api/approved/` | internal (X-API-Key) | Log an approved article |

Send the token as `Authorization: Token <key>`.

## 6. UI/UX plan

Pages (all share one header with a role-aware menu):

* **Login / Register**: simple card form, role choice (reader/journalist).
* **Articles**: search box, card list (title, author, publisher, date, excerpt).
* **Article detail**: full text; Edit/Delete for permitted users; Approve for editors on pending articles.
* **My feed** and **Subscriptions** (readers): follow publishers or journalists with one button each.
* **My articles / Write article** (journalists): pending items carry a "Pending approval" badge.
* **Review queue** (editors): pending articles with Approve, Edit, Delete.
* **Newsletters**: list, detail, create/edit form with approved-article checkboxes.

Menu by role: Reader = Articles, Newsletters, My feed, Subscriptions.
Journalist = Articles, Newsletters, My articles, Write article, New newsletter.
Editor = Articles, Newsletters, Review queue. Layout is a single column that
collapses cleanly on phones; buttons are large and high-contrast.
