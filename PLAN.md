# 🦊❄ Yukidama — Personal Finance & Budget Tracker (Plan)

A self-hosted money tracker: daily spending, income, budgets, subscriptions, bills, installments, saving goals, charts and a look ahead at the coming months.
Several people can have an account, each with their own completely separate money, and you can open or close registrations at any time.
It's a sibling of **Tilkinin Evi** (manga), **Kutup's Blog**, **Yukibin** (files) and **kutuptilkisi.dev**, and matches them **in style only**. The sites are separate and don't link to each other (only the hub links out).

**The name**: *yukidama* (雪玉) is Japanese for *snowball*. Small savings that roll into something big, and a relative of *Yukibin*.

**The feeling:** *Kutup is getting ready for winter.* Real arctic foxes hide food in the snow for the cold months. Here Kutup keeps a tidy little pantry:
income fills it, spending takes from it, and every saving goal is a snowball that grows as you add to it.
It's **cute, pastel and foxy**, but a **tool first**: adding an expense takes seconds, and numbers are always plain and exact.

**The four questions it answers** (every feature should help with one of them):
1. *Where did my money go?*
2. *What do I still have to pay this month?*
3. *How much can I safely spend?*
4. *When will I reach my goal?*

**Tone:** warm, short, and **never judging**. No shaming about overspending, no jokes about being broke.

**Language:** English only, like the blog and Yukibin. Currency, number and date formats are a setting per person.

Backend: **FastAPI + SQLite only**. Frontend: **server-side rendered (Jinja2) + HTMX + a little vanilla JS**. No Node build step, one Docker image.

---

## 1. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Web framework | FastAPI (uvicorn, 1 worker) | Same as the other sites |
| DB | SQLite in **WAL mode** + **FTS5** | One file to back up; plenty for a handful of people |
| Money | **Whole numbers in the smallest unit** (cents), never floats | `0.1 + 0.2` must be exactly `0.3` here |
| Templates | Jinja2 + HTMX (vendored) | Live totals, inline edits, filters without an SPA |
| Charts | **Server-rendered inline SVG** + a small tooltip script | Extends Yukibin's `charts.py`; matches both themes, no chart library |
| Passwords | `argon2-cffi` | Same as Yukibin |
| Two-factor login | `pyotp` (TOTP) + `segno` for the QR code | Optional per person; worth having for money data |
| Exchange rates | `httpx`, one free daily source (§4.13) | Only used if someone has more than one currency |
| Receipts | Pillow + pillow-heif | Phone photos → WebP, location data removed |
| Phone | **PWA** (manifest + small service worker) | "Add to home screen", opens straight on quick add |
| Deploy | Dockerfile + `docker-compose.yml`, `/data` volume | `docker compose up -d` |

**Reuse from Yukibin** (copied and adapted, not imported, so the apps stay independent):

| From Yukibin | Used for |
|---|---|
| `config.py`, `siteconfig.py` | env > saved in admin > `config.yml` > defaults; settings that change live, without a restart |
| `accounts.py`, `auth.py` | owner / admin / user, invites, sessions, API keys, CSRF, rate limits, and the `closed / invite / open` registration modes. File groups and quotas are dropped |
| `db.py`, `backups.py`, `scripts/restore.py` | migrations, daily snapshots, one-click backup and restore |
| `alerts.py`, `secretbox.py` | browser notifications (Web Push, `webpush.py`) / ntfy sending; encrypted storage of people's own addresses |
| `charts.py`, `charts.js` | the base for all charts |
| `style.css`, fonts, `sprite.html`, `kutup.html`, `app.js`, `ui.js` | palette, dark mode, paw cursor, chips, fox dropdowns, dialogs, toasts |

---

## 2. Data model

```
user        id, username UNIQUE, display_name, password_hash, role (owner | admin | user)
            totp_secret_enc NULL, disabled, created_at, last_login_at
            prefs: base_currency, timezone, date/number format, week_start, month_start_day, theme, hide_amounts, onboarded
session, invite, api_key, recovery_code, reset_link, audit_log       -- as in Yukibin (keys, codes and links hashed)

account     -- where money is
  id, user_id, name, kind            -- cash | bank | savings | credit_card | loan | asset
  currency, opening_balance, opening_date
  is_everyday     BOOLEAN            -- counts for "safe to spend"
  in_net_worth    BOOLEAN
  credit_limit, statement_day, due_day, pay_from_account_id   -- credit cards only
  color, icon, sort, archived_at

category    id, user_id, parent_id NULL (one level), name, kind (expense | income), type (need | want | saving | NULL),
            icon, color, sort, archived_at
tag         id, user_id, name, color
payee       id, user_id, name, default_category_id, default_account_id

tx          -- everything that happened
  id, user_id, kind                  -- expense | income | transfer | adjustment
  date, account_id, amount           -- amount in the account's currency; a refund is a negative expense
  to_account_id, to_amount           -- transfers: one row, both sides (to_amount differs between currencies)
  rate_to_base                       -- exchange rate on that day, frozen so old reports never change
  payee_id, note, occurrence_id NULL, goal_id NULL, import_id NULL, import_hash NULL
  created_at, updated_at, deleted_at NULL          -- trash, 30 days
tx_split    tx_id, category_id NULL, amount, note  -- always at least one row for income/expense
tx_tag      tx_id, tag_id
receipt     id, user_id, tx_id, path, width, height

schedule    -- everything that repeats or is planned (§4.3, §4.4, §4.5)
  id, user_id, kind                  -- income | bill | subscription | installment | loan | transfer | goal
  name, account_id, to_account_id, goal_id, category_id, payee_id
  amount, is_estimate                -- "the electricity bill is about 60"
  every_n, unit (day | week | month | year), anchor_date, shift (none | before | after)   -- weekends
  total_count NULL, first_number     -- installments: 12 payments, starting at number 4
  ends_on, paused_at, cancelled_at, autopay BOOLEAN, remind_days_before
  trial_ends_on, url, rating, last_used_on, notes     -- subscriptions
schedule_price  schedule_id, from_date, amount        -- price history
occurrence  -- one due payment ("rent, March")
  id, schedule_id, original_due, due_on, amount, status (due | paid | skipped), tx_id NULL
  UNIQUE(schedule_id, original_due)

card_statement  id, account_id, closes_on, due_on, amount, minimum NULL, adjusted BOOLEAN

budget      id, user_id, category_id NULL, amount, rollover, from_month, to_month NULL   -- NULL category = whole month
budget_override  budget_id, month, amount             -- "December is different"
goal        id, user_id, name, icon, color, target_amount, currency, target_date NULL, priority, note, status (active | reached | archived)
goal_entry  id, goal_id, account_id, date, amount, tx_id NULL      -- + set aside, − taken out

fx_rate     date, currency, rate, source
import_batch, import_profile, category_rule, notification, notify_channel
tx_fts      FTS5 (payee, note, tags, split notes), 'unicode61 remove_diacritics 2'
```

### Rules that keep the numbers right
- **Balances are calculated, not stored**: opening balance + everything after it. There's no second number to drift out of step.
- **A transfer is never spending or income**, and **paying a credit card is a transfer**. The coffee was the expense, on the day you bought it. This one rule prevents the most common mistake in finance apps: counting card spending twice.
- **Splits always add up** to the transaction, checked on save.
- **Dates are the person's local dates**. A purchase at 00:30 belongs to that day in their time zone.
- **Months can start on payday**: with `month_start_day = 15`, "March" runs from 15 March to 14 April everywhere (budgets, charts, this month).
- **Day 31 in short months** uses the last day, always worked out from the original date, so 31 Jan → 28 Feb → **31** Mar.
- **Repeats can't double up**: the `UNIQUE` on `occurrence` means a restart or a job that runs twice never creates a payment twice.
- **Every query is limited to one user**, in one shared layer (`scope.py`) instead of by memory in each route. Tests try to open every page and API route with someone else's ids and must get a 404.

---

## 3. Pages

| Page | What's there |
|---|---|
| **Home** `/` | Safe to spend, this month at a glance, what's due next, goals, latest transactions, quick add |
| **Spending** `/transactions` | Every transaction by day, search, filters, bulk edit |
| **This month** `/month` | The payment checklist and calendar: paid, due, overdue |
| **Budgets** `/budgets` | Limits per category, what's left, pace |
| **Subscriptions** `/subscriptions` | Every subscription with real monthly and yearly cost |
| **Installments** `/installments` | Plans, progress, what each coming month already costs |
| **Goals** `/goals` | Snowballs, plans, "what if" |
| **Accounts** `/accounts` | Balances, cards, net worth |
| **Charts** `/charts` | Reports and trends |
| **Look ahead** `/ahead` | Forecast for the next 1–12 months |
| **Settings** `/settings` | Profile, categories, tags, rules, notifications, security, import/export, API keys |
| **Admin** `/admin` | Registration switch, people, invites, site settings, backups, activity |

On phones the menu is a bottom bar: home · spending · **＋** · this month · more.

---

## 4. Features

### 4.1 Quick add (the most used screen)
- A **＋** button on every page, and the `N` key. Phones get a big number pad.
- Only the **amount** is required. Date is today, the account is the last one used, and the category is guessed from the payee.
- **One-line entry**: `3,50 coffee`, `45,50 groceries @card #home yesterday`. It shows what it understood before saving. Accepts `1.234,56` and `1,234.56` according to your number format, and small sums (`45+30+12`).
- **Favourites**: one-tap buttons for things you buy often. The app suggests them from repeated entries.
- **Splits** (one receipt, three categories), receipt photo, tags, note, refund switch.
- After saving, the toast says something useful: *"saved. 34 € left for groceries this month"*, with **undo**.

### 4.2 Transactions
- Grouped by day with day totals; month switcher at the top; "load more" via HTMX.
- **Daily spending calendar**: a month grid shaded by how much you spent each day, with quiet days marked by a small snowflake. Click a day to see it.
- Filters: dates, category, account, tag, payee, amount range, type, "no category yet". They live in the URL and can be saved with a name. A total of the filtered list is always shown.
- Inline edit, duplicate, bulk change (category, tag, account), bulk delete, trash with restore.
- **Rules**: "payee contains *Migros* → Groceries". Offered after you've fixed the same thing twice, with an option to apply it to old entries (it lists them first).

### 4.3 Income
- One-off or repeating (salary, scholarship, freelance), with several sources.
- **Expected and received are different.** A salary due on the 15th only counts once you tick it as received (or if it's set to automatic). The amount can be corrected at that moment.
- Income by source over time, plus your average month, which helps with irregular income.

### 4.4 This month: the payment checklist
Everything that has to be paid this month in **one list**: bills, rent, subscriptions, installments, loan payments, credit card bills, planned transfers and goal contributions.

- Grouped into **overdue · today · this week · later · paid**, each with a paw checkbox. Ticking it asks for nothing: it creates the transaction with the expected amount, date and account, and offers "change amount" and undo.
- A progress line: *"9 of 14 paid · 625 € still to go"*, with Kutup walking along it.
- **List or calendar** view, and any past or future month.
- Per payment: pay, pay part of it, skip once, move to another day, edit just this one or all following ones.
- **Automatic** items (`autopay`) tick themselves on their day. Everything else waits for you.
- Unpaid items stay visible as overdue in the next month until they're paid or skipped.
- **Two totals, no double counting:** *"leaves your bank this month"* and *"spent this month"*. Something charged to a card shows a small card tag and is part of the card's bill, so it isn't also added to the first total.

### 4.5 Subscriptions
- Name, price, currency, how often (weekly to yearly, or every N), next date, account, category, link to the cancel page, free-trial end.
- **Real cost**: everything converted to per month and per year. *"11 subscriptions: 114 € a month, 1.368 € a year."*
- **Price history** with a note when something got more expensive (*"+25% since last year"*).
- Reminders before renewal and, more importantly, **before a free trial ends**.
- **Worth it?** A small paw rating and a "last used" date. Things you rarely use and pay a lot for are listed as *"maybe let these go?"*, with the yearly saving and which goal it would speed up.
- Pause, or cancel with an end date. Cancelled ones stay in an archive with the total you spent on them.
- **Find subscriptions**: looks through your transactions for the same payee at regular intervals and asks if you'd like to track them.

### 4.6 Installments (pay monthly / *taksit*) and loans
- Enter the total and number of payments (*1.200 € in 6*), or the monthly amount and number. Fees or interest are shown separately as the extra cost.
- **Live preview** before saving: every payment with its month, and how each of those months will look with it added.
- Already halfway? Start at *"payment 4 of 12"*. Earlier payments are not invented as transactions.
- Amounts that don't divide evenly are exact: the first payment takes the few extra cents.
- **Each payment counts as spending in its own month**, so a phone bought in 12 payments doesn't ruin one month's budget. What's left to pay is a debt, so it's subtracted from net worth and from the card's available limit from day one.
- **"Already spoken for"** chart: how much of each coming month is taken by installments, and the month when each plan ends.
- Pay off early, cancel or refund.
- **Loans** use the same system: payments left, total left (including future interest), end date. **Pay-off planner** for several debts: smallest first (*snowball*, naturally) or highest interest first, with the end date and total interest of each.

### 4.7 Credit cards
- Statement day, due day, limit and the account it's paid from.
- Each period makes a **statement** that appears on the *this month* checklist with its due date. The amount can be corrected to match the bank's.
- Shows: owed now, this statement, next statement so far, installments still to come, limit left.
- When buying, a hint says *"this will be on the bill due 5 April"*.
- Ticking the bill makes a **transfer** from your bank account to the card. Partial payments work, and the rest carries over.

### 4.8 Budgets
- A monthly limit per category (subcategories count towards their parent) and an optional limit for the whole month.
- Each bar shows spent, left, **and pace**: a small paw marks where today is in the month, so 60% used on day 10 is easy to spot.
- Upcoming bills in the category are shown as a lighter part of the bar: *"200 left, but 150 is for Thursday's bill"*.
- **Rollover** per budget: carry over what's left (and optionally what's overspent). Different amounts for special months.
- **Suggest budgets** from your last 3 months, and a **50 / 30 / 20** view (needs / wants / savings) based on category types.
- "Copy last month" and "move 100 from *eating out* to *groceries*".
- States: mint (fine), fox-orange (80%), soft red (over). Always with words, never by colour alone.

### 4.9 Safe to spend
The big number on the home page:

```
  money in your everyday accounts
− money set aside for goals in those accounts
− what you owe on credit cards right now
− unpaid payments until your next income (or the end of the month, if there's none)
− goal contributions planned until then
= safe to spend        ÷ days left = per day
```

- Click it to see exactly these lines with their items. No mystery numbers.
- Income you're still waiting for is **never** included. The card bill itself isn't subtracted again, because the full card debt already is.
- If it goes below zero, it says so calmly and lists what could move.

### 4.10 Saving goals
- Name, picture or icon, target, optional date. It's drawn as a **snowball that grows**, and becomes a snowfox when it's reached.
- **Setting money aside isn't spending.** Money stays in its account but is marked for the goal, so one savings account can hold several goals. The app warns if you've set aside more than the account holds.
- **Plan**: with a date, it says what you need per month (*"125 € a month to get there by August"*). Without one, it says when you'll arrive at your current pace.
- Contributions: by hand, a fixed amount every payday, or **round-ups** (each expense rounded up to the next 10, collected once a week).
- **What if** slider: *"+200 a month = 2 months earlier"*, or *"without these two subscriptions = 5 weeks earlier"*.
- Buying the thing: "use this goal" pays from the goal and closes it.
- Special types: **emergency fund** (target = N months of your real essential spending) and **yearly costs** (insurance, taxes: split into monthly amounts).
- **Wishlist**: things you'd like, with a cooling-off time. After it, Kutup asks if you still want it. *Yes* turns it into a goal.

### 4.11 Look ahead: forecasts and previews
- **Balance line** for the next 1–12 months: known payments and income as steps, everyday spending as an estimate (median of your recent months) with a soft band for "could be a bit more or less". Known and estimated parts look different and are labelled.
- **Warnings**: *"on 28 March your bank account could drop to about −300"*, with the payments responsible.
- **Month preview**: any future month with its expected income, fixed payments, budgets and what's left.
- **Can I afford it?** Type a price, one-off or in installments. It shows safe to spend, the lowest point ahead and your goals, before and after. Nothing is saved.
- With under a month of history, it says it's still learning and only uses what you've planned.

### 4.12 Charts
Range picker: this month · 3 / 6 / 12 months · year · custom. Each chart links to the transactions behind it, has hover details, and a table view.

| Chart | Form |
|---|---|
| Income vs spending per month | Paired columns, with the saved amount |
| Spending by category | Sorted bars with share and change; click to see subcategories |
| This month vs last month vs average | Running total lines by day |
| Daily spending | Calendar heatmap |
| Category over time | Columns, one category or a few compared |
| Where money goes | Flow from income to categories and savings |
| Net worth | Area, with what you own and owe |
| Savings rate | Line, % of income |
| Fixed vs flexible costs | Stacked columns |
| Top payees, tags | Bars |

- **Month in review**: on the first day of a month, a short page about the last one: totals, biggest change, best day, goals, one gentle suggestion. A **year in review** in January.
- **Insights** are simple, explainable rules (*"eating out is 40% above your usual"*), not AI. Each can be dismissed.

### 4.13 Accounts, currencies and net worth
- Cash, bank, savings, cards, loans and **assets** you value by hand (gold, a car, investments), with a value history.
- **Check balance**: type what the bank says. The difference becomes an adjustment you can look into, kept out of spending charts.
- Each account has a currency; totals use your base currency. Rates come once a day from one provider file (`rates.py`, default Frankfurter / ECB data; exact source confirmed while building), can be typed by hand, and the last known one is used if the source is down. Only currency codes are ever sent out.

### 4.14 Reminders
- In the app (a bell), and optionally as **browser notifications** (Web Push) or your own **ntfy** topic. Email is out of scope.
- Choose what you want: due soon, overdue, trial ending, budget at 80% / 100%, low balance ahead, goal reached, monthly review. One daily summary at a time you pick, not a message per item.
- Messages **leave amounts out** unless you turn them on, because they pass through other services.
- **Calendar feed**: a private `.ics` link with your due dates for Google / Apple Calendar. Can be reset, also without amounts by default.

### 4.15 Import, export, API
- **CSV import**: upload a bank file, match the columns once (saved per bank), handles Turkish encodings, decimal commas and separate in/out columns. A **preview** marks new rows, probable duplicates and guessed categories. A whole import can be undone.
- **Export**: transactions as CSV, and **all your data** as one JSON + receipts zip that can be imported into another copy of the site.
- **API keys** with scopes (`tx:write`, `read`) for phone shortcuts and scripts: `POST /api/v1/quick {"text": "3,50 coffee"}`.

### 4.16 First visit
A short, skippable setup: currency, month start → first account and its balance → **starter categories** as chips you tick (nothing is added unless you choose it) → repeating income → a first goal. Every empty page explains itself with one sentence and one button.

---

## 5. People and registration

### 5.1 The registration switch
At the top of **admin**, one switch with three positions. It works **immediately**, with no restart:

| Mode | Who can join |
|---|---|
| **closed** (default) | Nobody. Admins can still create accounts |
| **invite** | People with an invite link (number of uses, end date) |
| **open** | Anyone who can reach the site |

- **Close by itself**: optionally at a date and time, or after N new accounts, so an open door isn't forgotten. The admin page shows a clear badge while it's open.
- Checked again when the form is **sent**, not only when it's shown. The register link disappears while closed, and `/register` shows *"the den is full right now"*.
- Closing doesn't affect existing accounts. Unused invites stop working in closed mode and work again in invite mode.
- Open mode has rate limits per address, a hidden trap field for bots and an optional maximum number of accounts.
- Every change is written to the activity log.

### 5.2 Accounts
- **Roles**: `owner` (you, from `.env` on first boot), `admin`, `user`.
- **Admins never see anyone's money.** They see name, last login, storage used and whether two-factor is on. There's no "view as". To be honest about the limit: whoever runs the server can read the database file, and the register page says so.
- Forgotten password: there's no email, so an admin creates a one-time reset link that works for 24 hours. It doesn't turn off two-factor; recovery codes do that, or the owner with a script on the server.
- People can export everything and **delete their own account** (password needed, 7 days to change their mind).
- Separate money per person. Sharing with a partner or flatmates isn't part of this version (§11).

---

## 6. Look & feel: Kutup's winter pantry

Same rule as the blog and Yukibin: **every functional element gets a fox/cozy twist**, and clarity wins every time.

### 6.1 Base (shared with the other sites)
- **Same palette** (CSS variables): snow `#FFFFFF`, frost `#F4F8FC`, ice-blue `#CDE7F7`, fox-orange `#FFB37C`, sakura `#FFC9DE`, mint `#C8F0DF`, lavender `#DCCFF5`, warm grey-brown text `#5B4B4B`. Same **"night snow"** dark theme.
- **Same fonts**: Nunito (body), Baloo 2 (headings and big numbers), JetBrains Mono (table amounts, dates). Amounts are right-aligned with equal-width digits so columns line up.
- **Kept**: paw cursor (type "paw" to switch), rounded panels, soft shadows, fox-eared tag chips, paw status lights, fox dropdowns, `✧ ❄ ♡ ⋆ 🐾` used gently. The background pattern swaps envelopes for coins, acorns and snowballs.
- Pastels fill areas; the deeper shades (`--mint-deep`, `--fox-deep`…) draw lines and text so charts stay readable in both themes.

### 6.2 Kutup, pantry edition
Original inline SVG poses in the same style:

| Pose | Where |
|---|---|
| In a scarf, holding a coin purse | header logo |
| Rolling a snowball | goals; bigger as the goal grows |
| Hugging a finished snowfox | goal reached |
| Ticking a list on a clipboard | this month |
| Asleep on a full pantry shelf | everything paid, empty lists |
| Looking through a telescope | look ahead |
| Counting with an abacus (from Yukibin) | charts |
| Holding a little umbrella | low balance ahead |
| Sniffing with a magnifying glass | search, no results |
| At the closed den door | registrations closed |
| Lost in the snow with a map | 404 |

### 6.3 Functional elements, fox-flavoured
- **Accounts** are pantry jars that fill up; credit cards are little cards with ears.
- **Budgets** are shelves with a paw marking today's pace.
- **Subscriptions** are labelled boxes with a small bell when renewal is near.
- **Installments** are paw prints in the snow: filled in for paid, outlines for what's left.
- **Income** is mint with `+`, **spending** is normal text with `−`. Red is only for overdue and over budget, so everyday spending never looks like a mistake.
- **Hide amounts**: an eye button (and the `H` key) turns numbers into `•••`, for opening the app on a bus. Remembered per device.

### 6.4 Microcopy
- Everything paid: *"all paid! Kutup is taking a nap. 🐾"*
- Over budget: *"groceries went 12 € over. want to move some from another shelf?"*
- Goal reached: *"the snowball is done! you did it ♡"*
- Empty goals: *"no snowballs yet. what are we saving for?"*
- Login: *"are you a friend of Kutup? 🦊"* · 404: *"this page rolled away in the snow ❄"* · error: *"something fell off the shelf. Kutup is on it."*

### 6.5 Easter eggs (each switchable in `config.yml`, all respect reduced motion)
1. Click Kutup: a hop and a random line (*"one acorn at a time."*, *"I hid some snacks for winter. somewhere."*).
2. Konami code: snow falls (same as the siblings).
3. Reach a goal: a small burst of snowflakes.
4. A coffee entry between 00:00 and 05:00: Kutup in a nightcap, *"at this hour?"*
5. Devtools console: ASCII Kutup guarding the pantry.

### 6.6 Quality
- Designed for phones first, since that's where expenses get added. Big touch targets, everything reachable by keyboard.
- WCAG AA contrast in both themes. Charts have text summaries and tables.
- Forms work without JS; HTMX makes them nicer.
- Pages stay under ~200 ms with 50,000 transactions (checked by a benchmark script, as in Yukibin).
- **Link previews**: only the login page has a preview card. No page ever puts personal data in its meta tags, and the site is `noindex`.

---

## 7. Security and privacy
- argon2 passwords, optional TOTP with recovery codes, server-side sessions you can see and end, login rate limits.
- CSRF tokens, `SameSite=Lax` secure cookies, strict Content-Security-Policy, no outside scripts, fonts or trackers.
- Receipts are served only to their owner, through the app, with location data removed.
- Pages are sent with `Cache-Control: no-store`. The service worker stores only the app's shell, **never amounts**.
- Notification targets are limited to the browsers' own push services (Google, Mozilla, Microsoft, Apple) and allowed ntfy servers, so the site can't be used to reach other machines on its network.
- CSV exports neutralise cells starting with `=`, `+`, `-` or `@` in text columns, so a spreadsheet can't run them.
- Logs never contain amounts, payees or notes.
- Secrets live in `.env`. TOTP secrets and webhook addresses are encrypted with a key derived from `SECRET_KEY`. Backups contain everyone's money data, so only the owner can download them, and the page says to keep them somewhere safe.

---

## 8. Project structure

```
financetracker/
├─ app/
│  ├─ main.py, __main__.py, config.py, siteconfig.py, db.py, strings.py
│  ├─ migrations/001_init.sql
│  ├─ auth.py, accounts_users.py, totp.py, registration.py     # people; the registration switch
│  ├─ scope.py              # every query goes through one user's scope
│  ├─ money.py              # whole-number money: parse, format, split evenly, convert
│  ├─ periods.py            # months that start on payday, repeats, short months, weekends
│  ├─ wallets.py            # accounts, balances, net worth, balance checks
│  ├─ transactions.py, categories.py, rules.py, quickadd.py, search.py
│  ├─ schedules.py          # bills, subscriptions, income: rules → occurrences → paid
│  ├─ installments.py, cards.py, debts.py
│  ├─ budgets.py, goals.py, wishlist.py
│  ├─ safe.py, forecast.py  # safe to spend; look ahead (plain functions, no database writes)
│  ├─ reports.py, insights.py, charts.py
│  ├─ rates.py, importer.py, exporter.py, receipts.py, calendar_feed.py
│  ├─ notify.py, alerts.py, jobs.py, backups.py, secretbox.py, embeds.py
│  └─ routes/  home, transactions, month, budgets, subscriptions, installments, goals, accounts, charts, ahead, settings, admin, api
├─ templates/  base.html, one per page, partials/ (sprite.html, kutup.html, quick_add.html…), admin/
├─ static/  css/, js/ (app.js, ui.js, quickadd.js, charts.js, eggs.js, sw.js, vendor/), img/, fonts/, custom/
├─ strings/en.json
├─ config/config.yml        # server, site (registration, time zone, default currency), rates, backups, notify, eggs, storage
├─ scripts/  demo.py (sample data in a separate folder), restore.py, bench.py, screenshot.py, reset_2fa.py
├─ tests/
├─ Dockerfile, docker-compose.yml, requirements.txt, .env.example
└─ PLAN.md, README.md
```

**Background job**, hourly and safe to repeat: create occurrences up to the end of next month, tick automatic ones, close card statements, get rates, send reminders, empty the trash, close timed registrations, daily backup. After downtime it catches up on the missed days.

---

## 9. Docker & config
Same setup as the other sites:
- `python:3.12-slim`, non-root user, `python -m app`, healthcheck on `/healthz`.
- Volumes: `./data:/data` (`app.db`, `receipts/`, `backups/`), `./config:/app/config:ro`, `./static/custom:/app/static/custom:ro`.
- `.env`: `SECRET_KEY`, `OWNER_USERNAME`, `OWNER_PASSWORD` (first boot only). The app refuses to start in production with the default `SECRET_KEY`.
- HTTPS through Caddy / Nginx. It's needed for the phone app and for secure cookies.
- Works fine on a home network or VPN only: nothing needs to be public.

---

## 10. Build order (milestones)

Each step leaves something usable. After step 4 it's good enough for everyday use.

1. **Skeleton and people**: shared pieces from Yukibin, palette and layout, login, roles, invites, **registration switch**, `scope.py` with its isolation tests, daily backups, Docker.
2. **Money core**: `money.py`, `periods.py`, accounts, categories, tags, transactions, splits, transfers, quick add, trash, setup.
3. **This month**: schedules and occurrences, bills, income, subscriptions, checklist and calendar.
4. **Budgets and home**: budgets with pace and rollover, safe to spend, home page.
5. **Cards and installments**: statements, installment plans with preview, loans, "already spoken for".
6. **Goals**: setting aside, plans, what-if, round-ups, yearly costs, wishlist.
7. **Charts**: all charts from §4.12, month in review, insights.
8. **Look ahead**: forecast, warnings, month preview, *can I afford it?*, pay-off planner.
9. **In and out**: CSV import, rules, export, API keys, receipts, currencies.
10. **Reminders and phone**: bell, browser notifications / ntfy, calendar feed, PWA.
11. **Kutup & look pass**: all poses, microcopy, empty pages, dark mode check, phone check, easter eggs.
12. **Security pass**: account deletion, full review of §7, benchmark. (Two-factor dropped: no bank logins or real money can be reached from here, so it isn't worth the extra step.)

**Tests that matter most**
- Money: parsing, rounding, splits and installments that always add up to the exact total.
- Dates: 31st of the month, leap years, months starting on payday, time zones, a job that runs twice or after a week offline.
- No double counting: a card purchase, its installments and the card payment, followed through balances, budgets, *this month*, safe to spend and net worth.
- Isolation: every route with another person's ids.
- Registration: each mode, closing while someone has the form open, timed closing.
- One **golden month**: a sample month with everything in it, and every number on every page checked by hand.

---

## 11. Out of scope (for now)
- **Bank connections.** They need paid providers and licences; CSV import covers it.
- Investment tracking with live prices (assets are valued by hand).
- Tax reports, invoices, business bookkeeping.
- Reading receipts automatically, AI categorising.
- Native phone apps, adding expenses offline (a likely "later" for the PWA).

**Maybe later**: **shared wallets** for couples or flatmates (shared accounts and budgets, who paid what, settling up). It changes who may see what, so it should be designed separately, after `scope.py` has proven itself.

---

## 12. Settled questions

| Question | Answer |
|---|---|
| Name | **Yukidama** |
| "Pay-in-month tracking" | **Paying for things in monthly installments** (§4.6). The *this month* checklist (§4.4) stays, since installments show up there next to the other payments |
| Language | **English only** |
| Default currency | **Euro (€)**; each person can change theirs |
| Sharing money between people | **Not for now**; everyone's money is separate (§11) |

Defaults I chose, easy to change later: "previews" means looking ahead and seeing the effect before saving (§4.11); Europe/Rome as the time zone for new accounts (each person can change theirs); registration starts `closed`.

---

## 13. Decisions log

| Question | Decision |
|---|---|
| Name | **Yukidama** |
| Language | English only |
| Default currency | Euro; other currencies are converted to it |
| Stack | FastAPI + SQLite (WAL) + Jinja2 + HTMX + vanilla JS, one Docker image, same as the siblings |
| Style | Same palette, fonts, dark mode and Kutup; "winter pantry" theme with snowball goals; tool first, never judging |
| People | Many accounts, each fully separate, no shared budgets for now; admins can't see anyone's money in the app |
| Registration | Closed / invite / open, switched live in admin, with optional automatic closing |
| Money | Whole numbers in the smallest unit; balances calculated, never stored |
| Credit cards | Spending counts on the day of purchase; paying the card is a transfer |
| Installments | Each payment counts in its own month; what's left counts as debt from day one |
| Goals | Money is set aside inside accounts, not spent |
| Everything that repeats | One `schedule` + `occurrence` system for bills, subscriptions, income, installments and contributions |
| Expected income | Never counts until it's received |
| Forecast and insights | Simple rules that can be explained, no AI |
| Categories | Nothing is added on its own; starter ones are offered during setup |
| Charts | Server-rendered SVG, extended from Yukibin |

---

## Implementation notes

**Milestones 1–11 are built.** Only 12 (two-step login, deleting your own account, security review, benchmark) is left.

Different from the plan, or worth knowing:
- Forms open in a little window through `[data-dialog]` links; the same address without JavaScript is a normal page (`layout` in `app/web.py`).
- Repeating payments get rows up to the end of next month; months further ahead are worked out only for looking at.
- Changing a repeating payment counts from its next date on. Paid and overdue ones stay as they were.
- "Bring-along" of payments happens on the first visit of the day and in the hourly job, so nothing depends on the server having been on.
- Moving money between budgets, and "only this month", are stored as overrides for that one month.
- A person's main currency is fixed once they have an account; other accounts can use another one.
- Backups leave out sessions and password links, and only the owner can make or download them.

From milestones 5–8:
- Installments, loans and card bills are all schedules (`total_count`, `first_number`), so there's no `card_statement` table: a bill is an occurrence whose
  `original_due` is the day the statement closed. An untouched bill follows late entries; one that was corrected by hand or partly paid stays.
- Only a card's latest bill is open. What wasn't paid on the one before is part of it.
- A loan with an interest rate counts in net worth without the interest that hasn't built up yet; the installments page shows both sums. There's no `loan` account kind.
- Goal money never moves by itself. A payday share and round-ups only mark it; “move it from …” makes a real transfer.
- Round-ups go up to the next 1, 5 or 10, for purchases (not planned payments), added up once a week. One goal at a time has them.
- A goal's pace leaves out the first deposit and says nothing in the first three weeks.
- Everyday spending in the forecast is the median of the last three full months. Purchases on a card leave the bank on that card's due day, or at the end of the month without one.
- Charts are HTML and stretched SVG from `app/charts.py`, without a library or `charts.js`. Three colours, checked for colour blindness in both themes, plus dashes and a table under each.
- Not built: the minimum payment of a card statement, and savings interest in the forecast.

From milestones 9–11:
- Every amount the reports use is stored in the main currency at the rate of its day; `from_amount` / `to_amount` keep what really left and reached the accounts. So charts and budgets never change afterwards when a rate does.
- Rates come straight from the European Central Bank's public files (not Frankfurter): no key, no request that says which currencies someone has.
- A credit card in another currency can't have an automatic monthly bill yet. Assets have no value history: "check the balance" corrects their value.
- A bank file's rows are compared with what's there by account, amount and three days; a row that fits a payment that's due ticks it off.
- A rule is offered when a name was put in the same category twice and others with that name have none.
- Reminders look at the general "days before" setting, not one per payment. Calendar and API keys are shown once and stored as a hash.
- The service worker keeps styles, scripts, fonts, pictures and the "no connection" page. There's no adding while offline.
- The access log leaves out search words and the secret part of links.
- Receipts aren't in the database backups; "all my data" has them.
- "Make it last" (`stretch.py`, `/last`) was added afterwards: a date instead of a payday, accounts for living or just for me, pockets inside a bank account. What's free is the lowest point of the living money before the date, so income that comes later can't be spent early.
- Subscriptions and repeating payments were two pages; they are one now (`/repeating`, `?show=subscription` narrows it down).

Not there yet: two-step login and deleting your own account (12).
Saving a filtered list under a name wasn't built; the address of a filtered list can be bookmarked instead.
The Docker image hasn't been built yet: there was no Docker on the machine this was written on.
