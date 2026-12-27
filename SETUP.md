# Setting up and running the site

The [README](README.md) explains what the project is and how it works. This page is only for
running it.

## Set it up for the first time

You need Python 3.13 and PostgreSQL 18.

1. Copy `.env.example` to `.env` and replace every `change-me`. If PostgreSQL's
   tools aren't in Homebrew's folder, also add `PG_BIN=` with the right folder.
2. Install the packages:

   ```bash
   python3.13 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
   ```

3. Open `psql -d postgres` and create the user and database, with the same
   password as `DB_PASSWORD`:

   ```sql
   CREATE ROLE lostfound_user LOGIN CREATEDB PASSWORD 'your-password';
   CREATE DATABASE lostfound OWNER lostfound_user;
   REVOKE ALL ON DATABASE lostfound FROM PUBLIC;
   ```

   `CREATEDB` is there so the tests can make their temporary database.

4. Create the tables:

   ```bash
   .venv/bin/python manage.py migrate
   ```

Homebrew's PostgreSQL doesn't check passwords for connections from the same
computer. To make it check this one, add these lines at the **top** of
`/opt/homebrew/var/postgresql@18/pg_hba.conf`, then restart PostgreSQL:

```
local   all   lostfound_user                  scram-sha-256
host    all   lostfound_user   127.0.0.1/32   scram-sha-256
host    all   lostfound_user   ::1/128        scram-sha-256
```

## Run the site

Open a terminal in this folder. Start the database (needed again after each
restart of your computer):

```bash
brew services run postgresql@18
```

Start the site:

```bash
.venv/bin/python manage.py runserver
```

Open <http://localhost:8000>. Press `Control` + `C` in the terminal to stop.

## Run the tests

```bash
.venv/bin/python manage.py test
```

Look for `OK` near the end. Tests use a temporary database, so your real
data isn't touched. Add `--parallel 4` to run them faster.

## Check for known holes

Packages get new holes over time, so check them again now and then. This installs the free
scanner in its own folder, away from the site:

```bash
python3.13 -m venv ~/pip-audit && ~/pip-audit/bin/pip install pip-audit && ~/pip-audit/bin/pip-audit --path .venv/lib/python3.13/site-packages
```

## Make a backup

Save the database and photos in one locked file, in the `backups` folder:

```bash
.venv/bin/python manage.py backup
```

Prove that the newest backup works. This doesn't touch your real data:

```bash
.venv/bin/python manage.py check_backup
```

- **Copy the file somewhere else too**, such as a USB stick.
- **Keep a copy of `BACKUP_KEY`** from `.env` in a safe place, away from the backups.
  Without it nobody can open them, not even you.

To bring a backup back, restore it into a new database, then set `DB_NAME` in `.env`
to that new name and restart the site. Backups from before a change to the site work too:

```bash
.venv/bin/python manage.py restore_backup backups/NAME-OF-THE-FILE.backup lostfound_restored
```

## Check for tampering

See if anyone changed the activity record, a claim or a chat message directly in the
database:

```bash
.venv/bin/python manage.py check_activity
```

## Accounts to practise with

| Role | Email |
|---|---|
| Student | `demo.student@college.edu`, `demo.student2@college.edu` |
| Staff | `demo.staff@college.edu`, `demo.staff2@college.edu` |
| Admin | `demo.admin@college.edu` |

There are two staff because nobody may decide about an item they posted. `demo.staff`
posted the umbrella and the keys, so use `demo.staff2` for claims on those.

They share one password: `DEMO_PASSWORD` in your `.env` file. To create or
reset them:

```bash
.venv/bin/python manage.py create_demo_users
```

To add a few made-up posts to practise with:

```bash
.venv/bin/python manage.py create_demo_items
```

To make your own admin account instead:

```bash
.venv/bin/python manage.py createsuperuser
```

## Who can open which page

| Page | Visitor | Student | Staff | Admin |
|---|---|---|---|---|
| Home `/` | Yes | Feed | Feed | Feed |
| Feed `/feed/`, lost `/lost/`, found `/items/`, archive `/lost/archive/` | Login page | Yes | Yes | Yes |
| Profile `/profile/` | Login page | Own only | Own only | Own only |
| Post an item `/items/new/`, `/lost/new/` | Login page | Yes | Yes | Yes |
| Edit a post | Login page | Own posts | Own posts | Own posts |
| Read private details | Login page | Own posts | Yes | Own posts |
| Remove a post | Login page | Own posts | Yes | Own posts |
| Claim an item | Login page | Not own posts | Not own posts | Not own posts |
| My claims `/claims/` | Login page | Own claims | Own claims | Own claims |
| Chats about claims, in `/chats/` | Login page | Own chats | All chats* | Own chats |
| Direct chats about lost items, in `/chats/` | Login page | Own chats | Own chats, and reported ones* | Own chats |
| Staff desk `/staff/` | Login page | No access | Yes | No access |
| Mark items as received, decide claims, start chats about them | Login page | No access | Yes* | No access |
| Activity `/activity/` | Login page | No access | Items and claims* | Accounts only |
| Manage users `/admin/` | Login page | No access | No access | Yes |

\* Except for items that staff member posted or claimed, and chats they are part of.

Each role gets only what it needs. [SECURITY.md](SECURITY.md) explains why.

## Change the college email domain

In `.env`, edit `ALLOWED_EMAIL_DOMAINS=college.edu`, then restart the site.

## Change the limits

In `config/settings.py`, look for `CLAIMS_IN_A_ROW` (3), `CLAIM_WAIT_HOURS` (3),
`CLAIMS_PER_DAY` (10), `HANDOVER_CODE_MINUTES` (15) and
`HANDOVER_CODE_WRONG_TRIES` (5). For lost posts, look for `LOST_POST_DAYS` (30),
`LOST_POST_AGAIN_DAYS` (7) and `LOST_POSTS_IN_FEED` (5). `LIMITS` has the ones for wrong
passwords, new accounts, reset emails, found posts, name changes, new direct chats and chat
messages. Restart the site after changing them.

## Where things are

| File | What it does |
|---|---|
| `config/settings.py` | All the site's settings |
| `.env` | Your secret passwords and keys. **Never share or upload it** |
| `accounts/models.py` | What a user is, and the three roles |
| `accounts/permissions.py` | Checks someone's role before opening a page |
| `accounts/forms.py` | The sign-up, login, name and password rules |
| `accounts/views.py` | What each page does |
| `items/models.py` | What a found item is, and who may see, edit or remove it |
| `items/forms.py` | The post form, the caption check and the search |
| `items/photos.py` | Checks photos and makes a clean copy |
| `claims/models.py` | What a claim, a handover code and a chat are |
| `claims/limits.py` | Who may claim now, and who has to wait |
| `claims/actions.py` | Everything that changes a claim: approve, reject, hand over |
| `claims/chats.py` | Who may read a chat, and saving messages |
| `lost/models.py` | What a lost post and a direct chat are, and who may see them |
| `lost/actions.py` | Everything that changes those: archive, post again, chat, report |
| `lost/views.py` | The feed, the lost pages and the direct chats |
| `lost/inbox.py` | Puts both kinds of chat in one list |
| `security/limits.py` | Counts tries, and makes people wait |
| `security/audit.py` | The activity record and its chain of fingerprints |
| `security/backups.py` | Makes, checks and restores locked backups |
| `security/middleware.py` | Refuses uploads that are too big, and tells browsers to run only our own scripts |
| `static/js/chat.js` | Shows new messages without reloading the page |
| `static/js/lost-items.js` | The moving background on the login page. Only decoration |
| `media/` | Uploaded photos. Not shared or uploaded with the code |
| `backups/` | Locked backup files. Not uploaded with the code either |
| `accounts/tests/`, `items/tests/`, `claims/tests/`, `lost/tests/`, `security/tests/` | The automatic tests |
| `templates/`, `static/` | How the pages look |
