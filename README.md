# ✧ Yukidama ✧

> [!WARNING]
> This project is vibecoded slop. You should double check your finances yourself. In case of a damage due to the code, I am not responsible for any damages. Use it at your own risk.

> [!NOTE]
> The project welcomes any fixes related to budgeting and the app. However, any extra feature is not promised to be added and is at my discretion to accept or reject such features.

A cozy winter pantry for your money, looked after by a small arctic fox. Yukidama is a self-hosted personal finance tracker
for you and a few people on your own server. Nobody sees anyone else's numbers, not even admins.

**New to budgeting apps?** Read **[GUIDE.md](GUIDE.md)**. It explains every page and every number with worked examples:
how "safe to spend" is counted, how card bills and installments work, what "make it last" does, and more.

## Contents

- [Features](#features)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Letting people in](#letting-people-in)
- [API](#api)
- [Connecting an AI (MCP)](#connecting-an-ai-mcp)
- [Privacy: what leaves the server](#privacy-what-leaves-the-server)
- [Backups](#backups)
- [Development](#development)
- [Contributing](#contributing)
- [License](#license)

## Features

- **Accounts:** bank, cash, savings, credit cards and things you own, in any currency. A "pocket" can sit inside a real bank account.
- **Everyday spending:** categories, tags, refunds, receipt photos, splits. One line fills in the form: `45,50 groceries @card #home yesterday`, `+1200 salary`.
- **Bills and subscriptions:** whatever repeats shows up on "this month" by itself. Ticking the paw makes the transaction.
- **Installments and loans:** each payment is spending in its own month, and the rest counts as a debt. Pay early, in parts, or all at once.
- **Credit cards:** give a card its statement and due day, and every bill shows up by itself, with its amount.
- **Safe to spend:** one number. The money in your everyday accounts, minus card debt, bills before your next income, and money set aside for goals.
- **Make it last:** for a scholarship or savings instead of a salary. Give it a date and what you live on, and it shows what's left over for anything else.
- **Budgets, savings goals, charts, and a look ahead** at your balance day by day.
- **Bank files (CSV):** you see the list first, nothing comes in twice, payments get ticked off, and a whole import can be undone. Rules sort them: "contains migros → groceries".
- **Reminders:** the bell, browser notifications (Web Push), your own ntfy topic, or your calendar. Amounts are only included if you ask.
- **Your data stays yours:** export everything, start over, or delete your account. The site can sit on your phone's home screen without storing your numbers there.
- **Keyboard shortcuts:** `N` adds something from anywhere, and `H` hides all amounts on this device.

## Getting started

### With Docker

```bash
cp .env.example .env        # fill in SECRET_KEY, OWNER_USERNAME, OWNER_PASSWORD
docker compose up -d --build
```

Open http://localhost:8000 and log in with the owner account from `.env`. Everything lives in `./data`.

### Without Docker

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
.venv/bin/python -m app
```

### On the internet

Put a reverse proxy with HTTPS in front (Caddy, Traefik, nginx…). Then:

- set `base_url` to your https address and turn on `secure_cookies`, in `config/config.yml` or admin → site;
- don't publish the app's port to the world: with a proxy in Docker, remove the `ports:` lines or bind them to `127.0.0.1`.

With an https address, the site refuses to start while `.env` still has the example secrets.

## Configuration

Secrets (`SECRET_KEY` and the owner account) go in `.env`. Everything else is in [`config/config.yml`](config/config.yml), and most of it
can also be changed live in admin → site. The order is: environment > admin page > `config.yml` > defaults.

### `repository`: where your copy's source code is

The footer of every page links to `site.repository`. By default it points to https://github.com/TunayAdaKaracan/yukidama.

**Since Yukidama is licensed under AGPL-3.0, this field must be set to the repository you are actually running the code from.** That applies
whatever your copy is: a fork, a changed copy, or this repository unchanged. The AGPL asks that everyone using a server running Yukidama can get
the source code of exactly what that server runs, changes included, and this link is how they find it.

```yaml
site:
  repository: https://github.com/you/your-yukidama-fork
```

## Letting people in

Admin → people has the switch: **closed** (nobody), **invite** (only with a link from admin → invites) or **open** (anyone). It works right
away, even for someone who still has the form open. It can also close by itself at a set time, or after a number of new accounts.
`REGISTRATION` in `.env` wins over the switch and locks it.

Anyone can delete their own account under settings, or clear all their data with "start over" and keep the account.

## API

Settings → API keys makes a key that can write, read, or both.

```bash
curl -X POST https://your.site/api/v1/quick -H "Authorization: Bearer yd_…" -H "Content-Type: application/json" -d '{"text": "3,50 coffee #work"}'
```

`GET /api/v1/summary`, `/api/v1/transactions` (same filters as the page) and `/api/v1/accounts` read.

## Connecting an AI (MCP)

An AI app can read your numbers and write things down for you: "can I afford a 300 € phone in 3 parts?", "add 3,50 for coffee". It works with
local models and online ones, as long as the app takes MCP servers over HTTP. It's off until the owner puts
`MCP=true` in `.env` and restarts (with Docker: `docker compose up -d`). While it's off nothing of it gets loaded, so it takes no memory.

1. Make a key in settings → API keys. *read my numbers* lets the AI look, *write things down* lets it change things, and it needs both to edit what's already there.
2. Give the app the address `http://localhost:8000/mcp` (or your own) and the header `Authorization: Bearer yd_…`.

LM Studio and Cursor take it like this in their `mcp.json`:

```json
{"mcpServers": {"yukidama": {"url": "http://localhost:8000/mcp", "headers": {"Authorization": "Bearer yd_…"}}}}
```

Claude Code:

```bash
claude mcp add --transport http yukidama http://localhost:8000/mcp --header "Authorization: Bearer yd_…"
```

An AI app that runs in Docker reaches Yukidama on the same computer at `http://host.docker.internal:8000/mcp`. Apps in the cloud, like claude.ai,
need Yukidama to be [on the internet](#on-the-internet) with https.

The AI can import bank files, add, change and delete transactions, mark payments, set or delete budgets, put money in goals, and make or delete goals, categories and repeating payments.
Deleted transactions go to the trash first, the rest is gone for good. It can't touch accounts and settings. A key that can only read can't change anything.

To import a file, give it to the AI in its own app (CSV, Excel, PDF, a photo, whatever that app can read) and say which account it's from. It picks the categories and enters the
rows, and Yukidama leaves out what's already there, ticks off bills and can undo the whole import. The AI has to write out every row, so with a small local model
a long file takes a while, and it's good to check what it made of it.

## Privacy: what leaves the server

Only these things, and all of them can be switched off:

- **Exchange rates.** The public rate file of the European Central Bank is downloaded once a day, only if someone uses a second currency. Nothing about anyone is sent.
- **Reminders.** They go to the browsers people switched them on in (only through the push services of Chrome, Firefox, Edge and Safari, encrypted so only that browser can read them), and to the ntfy servers listed in `config.yml`.
- **AI apps**, only if the owner turned them on and someone made a key for one. Everything the AI reads goes to whoever runs it. With a model on your own computer it stays there.

Those addresses are stored encrypted with `SECRET_KEY`. If you change the key, they have to be set again.

## Backups

One a day in `data/backups/` (the last 7), plus "back up now" and downloads in admin → backups. A backup holds everyone's money and the
password hashes, so keep it somewhere safe, and on another machine too. **Photos of receipts aren't in it**: copy `data/receipts/` as well.
Everyone can also take their own data along: import & export → all my data.

To put a backup back:

```bash
docker compose stop
docker compose run --rm yukidama python -m scripts.restore /data/backups/<file>
docker compose up -d
```

The database that was there is moved to `data/before-restore-…/`, never deleted.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest
python -m scripts.demo                                        # made-up money in demo-data/
DATA_DIR=demo-data OWNER_PASSWORD=kutup python -m app         # log in as kutup / kutup
python -m scripts.benchmark make /tmp/big 100000              # a made-up person with 100.000 transactions…
python -m scripts.benchmark time /tmp/big                     # …and how long every page takes for them
```

- `app/` has one module per topic (money, periods, wallets, transactions, schedules, installments, cards, budgets, goals, safe, stretch, reports, forecast).
- `app/routes/` holds the pages, and `app/scope.py` is the only way to reach a person's rows.
- `tests/test_lives.py` simulates whole lives (months of purchases, refunds, early and late payments, card statements, plans) and checks every number after every step against a separate model.
- The plan, and what's next, is in [`PLAN.md`](PLAN.md).

## Contributing

Fixes are welcome, especially anything where a number is wrong: a balance, a bill, safe to spend, the plan. Please include a test that fails
without your fix. New features are welcome to suggest, but whether they're added is at the maintainer's discretion (see the note at the top).

If you publish or host your own fork, remember to set [`repository`](#repository-where-your-copys-source-code-is) to your fork's address.

## License

Yukidama is free software: you can redistribute it and/or modify it under the terms of the **GNU Affero General Public License, version 3**,
as published by the Free Software Foundation. It comes with **no warranty**. See [LICENSE](LICENSE) for the full text.

In short: if you run a changed copy of Yukidama that other people use over the network, you have to offer them its source code, under the
same license. The footer's [`repository`](#repository-where-your-copys-source-code-is) link is there for that.
