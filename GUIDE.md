# The Yukidama guide

This guide explains what every page does and how every number is calculated. It assumes you have never used a budgeting app.

It follows one made-up person, **Mika**, from an empty app to four months of data. Each step adds one thing and shows which numbers change. The figures come from running these steps through Yukidama itself.

**Meet Mika.** Mika starts using Yukidama on **1 March 2027** with **1.000 €** in a bank account. During the guide, Mika adds:

| What | Amount | When |
|---|---:|---|
| salary | 900 € | on the 27th of each month |
| rent | 400 € | on the 8th |
| MusicBox, a music subscription | 12 € | on the 15th, paid automatically |
| phone bill | 10 € | on the 20th |
| a cash wallet | | used for pizza and coffee |

Mika's months run from the 1st to the last day. Everything Mika buys is listed in [part 20](#20-all-of-mikas-purchases), so you can check any sum.

**Every example starts with a box that says where we are**, so you never have to scroll back. There are two kinds:

> **Mika's story, 10 June 2027.** The date, what Mika has, and what is still to come.

> **A separate example.** A small situation made up for one feature. It isn't part of Mika's story, and everything you need is in the box.

**How to read it**

- In a hurry: read parts 1, 2 and 4, then keep [part 17](#17-reference-every-number-on-every-page) for looking things up.
- To practise safely: `start-demo.bat` opens a copy with made-up money (log in with `kutup` / `kutup`).
- Amounts are written the way the app shows them by default: `1.234,56 €`. You can switch to `1,234.56` in settings.

**Contents**

1. [Six ideas to know first](#1-six-ideas-to-know-first)
2. [Setting up](#2-setting-up)
3. [Adding what you spend and receive](#3-adding-what-you-spend-and-receive)
4. [Safe to spend](#4-safe-to-spend)
5. [Payments that repeat](#5-payments-that-repeat)
6. [Budgets](#6-budgets)
7. [Categories, rules and how Yukidama spots your habits](#7-categories-rules-and-how-yukidama-spots-your-habits)
8. [Importing a bank file](#8-importing-a-bank-file)
9. [Credit cards](#9-credit-cards)
10. [Installments and loans](#10-installments-and-loans)
11. [Goals and the wishlist](#11-goals-and-the-wishlist)
12. [Charts and reviews](#12-charts-and-reviews)
13. [Look ahead](#13-look-ahead)
14. [Make it last](#14-make-it-last)
15. [One action, every number](#15-one-action-every-number)
16. [Everything else](#16-everything-else)
17. [Reference: every number on every page](#17-reference-every-number-on-every-page)
18. [Why does it say that?](#18-why-does-it-say-that)
19. [A routine that works](#19-a-routine-that-works)
20. [All of Mika's purchases](#20-all-of-mikas-purchases)

---

## 1. Six ideas to know first

**Account.** A place where money is: a bank account, a wallet with cash, savings, a credit card. An account has a **balance**, which is how much is in it.

**Transaction.** One thing that happened to your money. There are three kinds you add yourself:

| Kind | Example | Does your total money change? |
|---|---|---|
| spending | 30 € at the supermarket | yes, down |
| income | 900 € salary | yes, up |
| transfer | 50 € from the bank to your wallet | no, it only moved |

The third kind matters most. Taking cash out, moving money to savings and paying off a credit card are **transfers**. If you add them as spending, that money is counted twice.

**Category.** What the money was for: groceries, rent, fun. Categories make budgets and charts possible.

**Repeating payment.** Something you know is coming, such as rent, a subscription or a salary. You describe it once and Yukidama expects it each time.

**Budget.** A limit you set for a category in one month. It is a plan. It never moves or locks any money.

**Goal.** Money you mark as "not for spending". It stays in your account and only gets a label.

One principle runs through the whole app:

> **What happened** (transactions) is kept apart from **what is planned** (repeating payments, budgets, goals). A plan only becomes a transaction when it is paid.

---

## 2. Setting up

On the first visit, Yukidama asks for four things.

1. **Currency and number style.** The currency can't be changed once you have an account.
2. **The day your month starts.** Leave it at 1 unless you prefer to count from payday. With day 27, "March" runs from 27 March to 26 April, everywhere in the app.
3. **Your main account and what is in it now.** This is the *opening balance*.
4. **Categories.** Tick the ones you want. You can change them later.

### How a balance is calculated

```
balance = opening balance
        + income − spending              (from the opening day on, up to today)
        + transfers in − transfers out
        ± balance corrections
```

The balance is never stored. It is worked out again each time, so changing an old transaction corrects it at once.

Two consequences:

- **Transactions before the opening day don't change the balance.** They are already contained in the opening balance. They still appear in charts and lists.
- **Transactions on the opening day do count.** The opening balance should therefore be what you had *before* that day's purchases.

### The options of an account

Under **accounts → pencil**:

| Option | What it does |
|---|---|
| *I spend from this account* | makes it an **everyday account**. Only these count for "safe to spend" and "look ahead" |
| *include it in my total* | adds it to your net worth |
| *this money is for* living / just for me | only matters with "make it last" ([part 14](#14-make-it-last)) |
| *is it part of another account?* | makes it a **pocket**: money that is in the same bank account, but that you want to see separately |

Things you own, such as a car, can be added as "something I own". They count towards net worth, but can't be spent.

**If the balance doesn't match your bank,** use *balance doesn't match?* on the accounts page and type the real amount. Yukidama adds a correction for the difference. It changes the balance, but counts as neither spending nor income.

> **Mika's story, 1 March 2027.** Mika's first step: one bank account with 1.000 €, marked as *I spend from this account*. No transactions and no repeating payments yet.

---

## 3. Adding what you spend and receive

Press **+ add** (or the key `N`) from any page.

### The one-line shortcut

At the top of the form you can type a whole sentence. Yukidama fills in the form, and you check it before saving.

| You type | It understands |
|---|---|
| `30 market` | spent 30 € at "market", today |
| `4,50 cafe #friends yesterday @wallet` | 4,50 € at "cafe", yesterday, from the wallet, with the tag *friends* |
| `+900 salary` | income of 900 € |
| `45+30-5 market` | sums work too: 70 € |

`@` picks the account, `#` adds a tag, `+` means income. For the day, use `today`, `yesterday`, a weekday (the last one that has been), or a full date such as `2027-03-04` or `4.3.2027`.

### Mika's first five days

> **Mika's story, 1 to 5 March 2027.** Mika has 1.000 € in the bank and adds a cash wallet with 0 €. Nothing repeating is set up yet. "Money in accounts" below means the bank and the wallet together.

| Day | What happens | Money in accounts | Spent this month |
|---|---|---:|---:|
| 1 March | starts | 1.000 € | 0 € |
| 1 March | 30 € groceries | 970 € | 30 € |
| 2 March | 20 € bus | 950 € | 50 € |
| 3 March | **transfer** of 50 € to the wallet | 950 € | 50 € |
| 4 March | 60 € shoes | 890 € | 110 € |
| 5 March | **refund** of 20 € from the shoe shop | 910 € | 90 € |

Two rows are worth a second look.

- **The transfer changed nothing.** The money is in another place, but Mika is no poorer.
- **The refund lowered the spending** instead of counting as income. Clothes cost 40 €, not 60 €. To add one, tick *it's a refund* under "note, tags, refund".

### Other things you can do with a transaction

- **Split into parts.** One receipt of 50 € can be 30 € groceries and 20 € home. Each part counts in its own category. The parts have to add up exactly.
- **Tags** cut across categories. `#holiday` can mark a train ticket, a hotel and a dinner, and the charts then show what the holiday cost altogether.
- **Photo of the receipt.** The picture is stored; the location and camera data in it are not.
- **A date in the future.** You can write down something that hasn't happened yet. "Safe to spend" and "look ahead" take it into account; the account balance waits for the day.
- **Buttons for things you often buy.** Anything with the same name and the same amount, three times or more in the last 90 days, appears as a button in the add form.
- **Trash.** Deleted transactions stay in the trash for 30 days and can be restored.

### Finding and changing many at once

The **spending** page lists one month. When you **search**, it looks through all time; a box beside the search field switches back to one month. You can also filter by category, account, amount, dates, tags, or "no category yet".

The totals at the top belong to the whole filtered list. If you filter by a category, only the matching *part* of a split purchase is counted.

To change many transactions, tick them or use **select all**, then choose a category, an account, tags or the trash. Holding Shift while clicking selects everything in between.

---

## 4. Safe to spend

This is the most important number in the app. It answers: *how much can I spend now without missing a bill before the next money arrives?*

```
safe to spend = money in your everyday accounts
              − what you owe on credit cards
              − unpaid bills due before your next income
              − spending, and moves to other accounts, already written down for later days
              − money set aside for goals in those accounts

per day       = safe to spend ÷ days until your next income
```

- **"Before your next income"** means up to the day before it. Without a planned income, it means the end of the month.
- **Expected income is never included.** Money counts once it has arrived. The same goes for a refund dated later, and for money coming back from savings later.
- **A move to savings written down for a later day is taken off**, like a repeating one: that money won't be there to spend. Paying a credit card isn't taken off, because the card's debt already is.
- **Overdue bills are included**, because they still have to be paid.
- Yukidama looks for the next income until the end of next month.

*How Kutup counts* on the home page shows these lines with your own numbers.

### How it reacts

> **Mika's story, 5 March 2027.** After the first five days ([part 3](#mikas-first-five-days)), Mika has **910 €**: 1.000 € − 30 € groceries − 20 € bus − 60 € shoes + 20 € refund. Nothing repeating is set up yet. March has 27 days left, counting today.

Now Mika adds the regular payments one at a time. Nothing is paid yet, but watch the number.

| 5 March | In accounts | Bills ahead | Safe to spend | Counted until | Per day |
|---|---:|---:|---:|---|---:|
| before | 910 € | 0 € | **910 €** | 31 March | 33,70 € |
| + rent, 400 € on the 8th | 910 € | 400 € | **510 €** | 31 March | 18,88 € |
| + phone 10 € and music 12 € | 910 € | 422 € | **488 €** | 31 March | 18,07 € |
| + salary, 900 € on the 27th | 910 € | 422 € | **488 €** | 26 March | 22,18 € |

The bank account still says 910 €, but 422 € of it is already promised. This is why the bank's number is misleading, and why this one exists.

How the per-day numbers come about: 910 € ÷ 27 days = 33,70 €. Once the salary is known, the money only has to last from 5 to 26 March, which is 22 days: 488 € ÷ 22 = 22,18 €.

So the salary didn't add 900 €. It only shortened the time the money has to last, from 27 days to 22, so each day gets more.

### Paying a bill changes nothing

> **Mika's story, 8 March 2027.** Nothing was bought since 5 March, so Mika still has 910 €. Waiting: rent 400 € (today), MusicBox 12 € (15th), phone 10 € (20th). The salary of 900 € comes on the 27th.

Today the rent is due, and Mika ticks it as paid.

| 8 March | In accounts | Bills ahead | Safe to spend |
|---|---:|---:|---:|
| before paying | 910 € | 422 € | **488 €** |
| after paying | 510 € | 22 € | **488 €** |

The rent had already been taken off. A bill lowers "safe to spend" when Yukidama learns about it, not when it is paid.

### Payday

> **Mika's story, 27 March 2027.** Since 8 March, Mika has paid MusicBox (12 €) and the phone (10 €) and spent 150 € on groceries, pizza and coffee ([part 20](#20-all-of-mikas-purchases)). That leaves 510 − 22 − 150 = **338 €**. The salary of 900 € is due today, but Mika hasn't ticked it yet. The *next* salary is on 27 April, and before it come April's rent (400 €), MusicBox (12 €) and phone (10 €): **422 €**.

| 27 March | In accounts | Bills ahead | Safe to spend | Counted until |
|---|---:|---:|---:|---|
| before ticking the salary | 338 € | 422 € | **−84 €** | 26 April |
| after ticking it | 1.238 € | 422 € | **816 €** | 26 April |

The negative number is worth understanding. On payday itself, Yukidama already looks to the *next* salary (27 April), so April's rent, music and phone are included. The salary of today isn't counted until you confirm that it arrived. **Tick your income when it comes in**, and the number is right again: 1.238 − 422 = 816 €, or 26,32 € a day for the 31 days until 26 April.

---

## 5. Payments that repeat

The **repeating** page holds four kinds: bills, subscriptions, income, and transfers (for example 50 € to savings every month).

Useful options:

- **It's paid automatically.** On the day, Yukidama marks it as paid and adds the transaction by itself. Without this option, you tick it.
- **The amount changes every time.** The amount is shown as "about".
- **If it falls on a weekend:** keep the day, or move it to the Friday before or the Monday after.
- **Free trial until.** You are reminded before it ends.
- **Worth it?** A rating for subscriptions. Those with a low rating are listed with their yearly cost.

A payment on the 31st falls on the last day of shorter months, then returns to the 31st.

### This month

The **this month** page is your checklist. Each payment is *overdue*, *today*, *next 7 days*, *later*, *paid* or *skipped*. Tapping the paw marks it as paid and creates the transaction. Tapping again undoes it.

Tap the name to pay a different amount, pay only a part, change just this one, or skip it.

Paid it some other way and typed it in with **+**? If the name and the account match a payment that's still due, and the amount is about the same (exactly the same for an installment), Yukidama ticks that payment off for you and says so. Then it isn't counted twice. A payment paid early, or an installment paid off at once, is never counted as everyday spending: the money only left sooner than planned.

- **"2 of 5 paid"** counts payments, without income and without skipped ones.
- **"Left to pay"** adds up what is still open, including anything overdue from earlier months.
- **"Leaves your bank account this month"** leaves out what goes on a credit card, because that leaves your bank later with the card's bill.

### Price changes and totals

If you change the amount, it applies from the next payment on. Past payments keep their old price, and the list shows the change since the first price, such as "+18%".

The totals per month convert every rhythm to a year first:

```
per month = amount × times per year ÷ 12        (day 365, week 52, month 12, year 1)
```

A weekly payment of 10 € is 520 € a year, so 43,33 € a month and not 40 €.

**Pause** and **I cancelled it** stop future payments. **Delete** removes the plan. All three keep what you already paid.

---

## 6. Budgets

A budget is a limit for one category in one month, or for the whole month together.

> **Mika's story, 10 March 2027.** The rent was paid on the 8th. Today Mika bought groceries for 35 € and pizza for 15 €. So far in March: groceries 65 € (30 € on the 1st and 35 € today) and eating out 15 €. Still to come this month: MusicBox 12 € on the 15th (category *subscriptions*) and the phone 10 € on the 20th (category *bills*). 22 days of March are left, counting today.

Mika sets four budgets:

| Budget | Limit | Spent | Left | Bills to come | Per day |
|---|---:|---:|---:|---:|---:|
| groceries | 160 € | 65 € | 95 € | 0 € | 4,31 € |
| eating out | 60 € | 15 € | 45 € | 0 € | 2,04 € |
| bills | 20 € | 0 € | 20 € | 10 € | 0,45 € |
| subscriptions | 20 € | 0 € | 20 € | 12 € | 0,36 € |

```
left    = limit + what was carried over − spent
per day = (left − bills to come) ÷ days left, today included
```

For groceries: 95 € ÷ 22 days = 4,31 €. For bills: (20 € − 10 €) ÷ 22 = 0,45 €, because the phone bill already has a claim on half of it.

### Reading the bar

```
groceries   [#############···|·····················]   41% used
bills       [//////////////////··|·················]    0% used, 50% promised
                                 ^
                          the paw: 32% of March is over

#  spent      /  bills still to come      ·  free
```

- **The paw shows how much of the month has passed.** If the filled part is beyond the paw, you are spending faster than the month goes by. On 10 March that is 10 of 31 days, or 32%. Mika has used 41% of the groceries budget, so slightly too fast.
- **The colour** changes at 80% used, and again once you are over.
- The bell reports a budget at 80% and at 100%.

A budget never blocks anything. If you go over, it simply says so.

### What happens with the rest

For each budget, you choose what the next month does.

> **A separate example.** One budget of 100 € a month, starting in January. The spending is the same in every column: 80 € in January, 130 € in February, 90 € in March. Only the choice is different.

| Spent | Start again from zero | Add what was left over | Add what was left, or take off what was overspent |
|---|---:|---:|---:|
| January: 80 € | 100 € → 20 € left | 100 € → 20 € left | 100 € → 20 € left |
| February: 130 € | 100 € → 30 € over | **120 €** → 10 € over | **120 €** → 10 € over |
| March: 90 € | 100 € → 10 € left | 100 € → 10 € left | **90 €** → 0 € left |
| April starts with | 100 € | **110 €** | 100 € |

The first is the simplest. The second rewards you for saving. The third is the strictest: overspending is paid back next month.

> **Mika's story.** Mika's groceries budget is 160 € with *add what was left over*. March: 135 € spent, 25 € left, so April has 160 + 25 = **185 €**. April: 140 € spent, 45 € left, so May has 160 + 45 = **205 €**. May: 160 € spent, 45 € left, so June again has **205 €**.

### More on the budgets page

- **Changing an amount** counts from the shown month on. Earlier months keep the limit they had.
- **Move money between budgets** shifts an amount for one month only.
- **Kutup suggests** proposes limits for categories without a budget: your typical month out of the last three, rounded up to the next 5 €.
- **Spent without a budget** lists the rest, so nothing goes unnoticed.
- **Subcategories** count towards their main category. If "groceries" contains "bakery", bakery purchases also use the groceries budget.
- **50 / 30 / 20** compares you with a common guideline: 50% of income for needs, 30% for wants, 20% kept. Each category is marked as a need or a want under *categories*. The income includes what is still expected this month.

> **Mika's story, May 2027.** Income: the 900 € salary.
> - Needs: rent 400 + groceries 160 + bus 20 + phone 10 = **590 €**, which is 66% of 900 €.
> - Wants: eating out 80 + coffee 15 + MusicBox 12 + a gift 30 = **137 €**, which is 15%.
> - Kept: 900 − 590 − 137 = **173 €**, which is 19%.
>
> The rent alone is 44% of the income, so 50% for needs isn't realistic for Mika. It is a guideline, not a rule.

---

## 7. Categories, rules and how Yukidama spots your habits

Yukidama doesn't send your data anywhere to do this, and there is no artificial intelligence involved. It follows a few fixed rules, listed here in full.

### How a category is chosen for you

**When you type a purchase,** the form suggests the category you last used for the same name. If the name is new but contains the name of a category ("weekly groceries"), the one-line shortcut suggests that category.

**When a purchase is saved or imported without a category,** your **rules** are checked. A rule says: *if the name contains "market", put it in groceries.* The longest matching text wins, so a rule for "amazon prime" goes before one for "amazon". Capital letters and accents don't matter.

For a bank file the order is: first your rules, then the category last used for that name.

Rules and suggestions **never change a category you chose yourself**.

### Suggested rules

If you put the same name in the same category at least twice, while other purchases with that name still have none, the home page says so:

> *5 from "Market" still have no category (March 2027 to April 2027). Put them in groceries too?*

This looks at all time, not just the open month. It lists every match first, and you can untick what doesn't belong.

### Changing a whole shop at once

Open one purchase, pick the category, and under *use this category for* choose the others too: either only those without a category, or all of them. Or search for the shop, **select all**, and change the category. Purchases you split by hand are left as they are.

### How repeating payments are discovered

The repeating page asks *"do these repeat?"* when purchases from one name fulfil **all** of these conditions:

| Condition | Weekly | Monthly | Yearly |
|---|---|---|---|
| paid at least | 4 times | 3 times | 2 times |
| every gap is | 6 to 8 days | 26 to 35 days | 355 to 375 days |

- every amount is within 20% of the latest one,
- the latest payment is recent, so it hasn't stopped,
- it isn't already on your list, and you didn't press *ignore*.

> **Mika's story, 10 June 2027.** Mika had a coffee at "Cafe" for 15 € on 20 March, 15 April and 15 May. That is 3 times, the gaps are 26 and 30 days (both between 26 and 35), and the amounts are equal. So Yukidama asks whether Cafe is a monthly payment, expected next on 15 June. It isn't, it's a coincidence, so Mika presses *ignore* and won't be asked again.
>
> "Market" is never suggested, although Mika goes there every week or so. The gaps vary between 5 and 12 days, which is neither weekly (6 to 8) nor monthly, and the amounts range from 30 to 40 €. That is a habit, not a repeating payment.

### Your usual month

Several pages speak of what you "usually" spend. It is always the **median** of the last three full months: sort the three amounts and take the middle one.

> **Mika's story, 10 June 2027.** The last three full months are March, April and May. Leaving out the rent, MusicBox and the phone (those are planned), Mika spent **240 €**, **220 €** and **305 €** ([part 20](#20-all-of-mikas-purchases)). Sorted: 220, **240**, 305. The median is **240 €**.

Why not the average? Suppose Mika had also paid a 500 € dentist bill in May:

| | March | April | May | Average | Median |
|---|---:|---:|---:|---:|---:|
| normal | 240 € | 220 € | 305 € | 255 € | **240 €** |
| with the dentist | 240 € | 220 € | 805 € | 422 € | **240 €** |

One unusual month would ruin the average. The median ignores it.

**Everyday spending** means spending from everyday accounts and credit cards that is *not* a repeating payment. Old rents from a bank file aren't linked to your plan, so Yukidama recognises them by a similar name and an amount within 20%, or by exactly the same amount within 4 days of the usual day. They are left out too.

It needs at least one full month of data. Until then, the pages say that they are still learning.

### Hints on the home page

| Hint | When it appears |
|---|---|
| *eating out is 122% above your usual* | the category normally costs over 20 €, and this month is at least 40% above the median of the last three |
| *MusicBox went from 12 € to 14 €* | a subscription became more expensive in the last 60 days |
| *5 things this month have no category* | five or more |
| *… still have no category* | the suggested rule above |
| *in April you kept 29%, the most in three months* | last month beat the two before it |

The home page shows two at most, the charts page five. The **×** hides one for good; the monthly ones can return in another month.

> **Mika's story, 10 June 2027.** Mika has had pizza five times this month at 20 €, so eating out is at **100 €**. In March, April and May it was 30, 45 and 80 €. Sorted, the middle one is **45 €**, so that is the usual. (100 − 45) ÷ 45 = **122% above**. The usual is over 20 € and 122% is over 40%, so the hint appears.

---

## 8. Importing a bank file

Under **menu → import & export**, choose the account and a CSV file from your bank. You see every line first, and decide what is added.

Each line gets one of these results:

| Result | Meaning | Ticked for you? |
|---|---|---|
| a category, or *no category yet* | new | yes |
| *ticks off "Rent"* | this is a payment you planned | yes |
| *looks like this one* | probably something you already added | **no** |
| *already here* | imported before | can't be added again |

Here is how each is decided, in this order.

1. **Imported before:** the same day, amount and text have already come in through a file. Importing the same file twice does no harm.
2. **Looks like this one:** a transaction with exactly the same amount exists in this account, at most **3 days** apart.
3. **Ticks off a planned payment:** an unpaid payment has exactly the same amount and is due within **5 days**. The names may differ. An installment, or money coming in, can also be up to **5 weeks early**: someone paid off next month's installment, or the money came early.
4. Otherwise it is **new**.

### Example

> **A separate example.** Someone adds a bank account to Yukidama with an opening balance of **1.000 € on 10 March**. On 17 March they add a cinema ticket of 12,50 € by hand, so the account shows **987,50 €**. A rent of 400 € is planned for 18 March and isn't ticked yet. On 20 March they import this file from their bank:

| Line in the file | Amount | Result |
|---|---:|---|
| 5 March, Old shop | −20,00 € | new, but before the opening day |
| 16 March, DORM FOUNDATION | −400,00 € | ticks off "Rent" |
| 17 March, CINEMA CITY | −12,50 € | looks like the cinema ticket, not ticked |
| 19 March, Market | −31,40 € | new |
| 19 March, Mum | +50,00 € | new |

The balance goes from 987,50 € to **606,10 €**, which is 987,50 − 400 − 31,40 + 50. The old shop is missing from that sum because it happened before the opening day. It still shows in March's spending.

The rent was counted **once**. The bank's line became the planned rent.

### Changing rows before you add them

Nothing is added until you press **add the ticked**, and the check page is also an editor. Your changes are kept, even if you leave the page and come back.

- **Click what a row becomes** (its category, or "no category yet") to open that row. There you can:
  - give it a nicer **name**, such as "Market" instead of "PAGAMENTO POS MARKET 0231",
  - pick a **category**,
  - say **what it is**: new spending or income, **the payment of a repeating payment** (any open one due within a month of the row, even with a different amount: the bank's amount is used), **an earlier payment** of a repeating payment or an installment plan (for history older than the plan: it's added as paid on the row's day, so the charts count it as a fixed cost, and the plan's own payments stay as they are), or **a move** to or from one of your accounts,
  - use the category for **every row of that name** in the file, and **remember it** as a rule for the next files,
  - **it repeats:** make a new repeating payment from the row. Rows of this month then pay it by themselves; older ones can be linked as earlier payments.
- **Do these repeat?** Names in the file paid at a steady rhythm are suggested, with the same rules as on the repeating page ([part 7](#how-repeating-payments-are-discovered)). One difference: a monthly payment seen only twice counts if the amount is exactly the same, because a statement often covers two months. Choose subscription or bill (or income), a category, and press **yes, add it**. The repeating payment is made on the spot, its rows in the file become its past payments, and it's expected again from the next date on. So *paid automatically* is safe to tick: it can only pay payments that come after the file. If the last one was long ago, untick *it still runs*: the history is kept and nothing new is expected. **No, it doesn't** stops the question for good; you can undo that on the repeating page.
- **Sort by name** lists every name in the file with its number of rows. Give each a category in one go. That is the quickest start for a new setup.
- **Linking teaches Yukidama the bank's name.** Link one "FONDAZIONE CAMPLUS" row to *Rent*, and the other rows of that name in the file pay Rent too. Your next files do the same by themselves, whatever the amount, and that name is never suggested as a new repeating payment. Numbers and references that change from row to row are ignored. The name is shown, and can be changed or cleared, on the repeating payment's form under *more → in bank files it's called*. To leave one row out, set it to new spending; changing the row you linked by hand undoes the link for the others too.
- **A row from before a plan never pays one of the plan's payments to come.** Say a Pay-in-3 plan is set up as "payment 2 of 3, on 12 January", and the file still has payment 1 from 12 December: that row is an earlier payment, so the plan still says 2 of 3 to go. A week early is fine (rent paid on the 28th for the 1st).
- **Installments and loans go by their amount too.** Several Pay-in-3 purchases often have the same bank name. Only rows with one of the plan's own amounts pay it; the other purchases stay ordinary spending.
- **Ticks** are kept as you click them. **Forget my changes to this file** starts the file over.

> **A separate example.** A fresh setup, with three months of history. The file has 14 rows "PAGAMENTO POS MARKET 0231" and 3 rows "DORM FOUNDATION". In *sort by name*, MARKET gets *groceries* with *rule* ticked. One dorm row gets the name "Rent" and *it repeats*. Then the other two dorm rows are linked as *an earlier payment of Rent*. After adding, every market purchase is in groceries, the rent counts as a fixed cost in every month, and the next file sorts the market by itself.

### Good to know

- **Different by a cent means no match.** The line is then added as something new, and the plan stays open, unless you link it in the editor. If that plan is also automatic, the payment is counted twice. In that case, delete one of them or correct the planned amount.
- **Own transfers.** Your bank lists a move to savings as an ordinary payment. Make a rule with *it's a transfer with → savings*, and later files treat it correctly.
- **The whole import can be undone** from the same page.
- **History is useful.** Two or three months of old statements give Yukidama a usual month straight away.

---

## 9. Credit cards

A purchase by card counts as spending **on the day you buy**, in that month's budget. The money leaves your bank weeks later. Yukidama keeps both facts straight.

Give the card a *statement day* (when the bill is closed) and a *due day* (when it has to be paid). Each bill then appears in "this month" by itself.

> **A separate example.** A bank account with 1.000 € on 1 March, and a credit card with a limit of 500 €. The card's bill closes on the 20th and has to be paid on the 5th of the next month. A salary of 900 € arrives on the 1st of each month. There are no other bills.

| Day | What happens | In the bank | Owed on the card | Safe to spend | Spent this month |
|---|---|---:|---:|---:|---:|
| 1 March | nothing | 1.000 € | 0 € | 1.000 € | 0 € |
| 10 March | 100 € headphones by card | 1.000 € | 100 € | **900 €** | 100 € |
| 22 March | 40 € books by card | 1.000 € | 140 € | **860 €** | 140 € |
| 1 April | 900 € salary | 1.900 € | 140 € | **1.760 €** | 0 € |
| 5 April | the card's bill is paid | 1.800 € | 40 € | **1.760 €** | 0 € |

- The headphones were bought before the 20th, so they are on the bill of 5 April (100 €). The books came after it, so they wait for the bill of 5 May.
- "Safe to spend" fell **on the day of the purchase**, although the bank still showed 1.000 €.
- On 22 March, 500 − 140 = **360 €** is still free on the card.
- **Paying the bill is a transfer.** It adds no spending and doesn't change "safe to spend". Adding it as spending would count the headphones twice.

```
free on the card = credit limit − owed − installments still to come on this card
```

What you don't pay of a bill is added to the next one.

---

## 10. Installments and loans

For something you pay off in parts, use **installments** instead of a repeating payment, because Yukidama then knows when it ends and what is left.

You enter either the whole amount or one payment, how many there are, and which number comes next. This also works for a plan that is already running. If an amount can't be divided evenly, the leftover cents go one each to the first payments, the way PayPal and most lenders do it: 369,29 € in three is 123,10 + 123,10 + 123,09, so the smaller payment comes last.

> **Mika's story, 10 June 2027.** Mika has 1.089 € in the bank and wallet, and no debts. June's rent is paid. Before the next salary on 27 June, MusicBox (12 €) and the phone (10 €) are still due, so safe to spend is 1.089 − 22 = **1.067 €**. June's spending so far: 580 €.

Mika buys a laptop for 600 €, in 6 monthly payments of 100 €, the first on 15 June.

| Number | Before | After | Why |
|---|---:|---:|---|
| spent in June | 580 € | 580 € | nothing has been paid yet |
| safe to spend | 1.067 € | 967 € | one payment falls before the next salary |
| net worth | 1.089 € | 489 € | the whole 600 € is a debt from the first day |

Each payment is spending in its own month and uses that month's budget.

**Already promised** shows how much of each coming month is spoken for. Mika's fixed costs are 422 € a month (rent 400, MusicBox 12, phone 10), and the laptop adds 100 € from June to November:

```
June        ████████████████████▒▒▒▒▒   522 €     █ other fixed costs   422 €
July        ████████████████████▒▒▒▒▒   522 €     ▒ installments        100 €
…
November    ████████████████████▒▒▒▒▒   522 €     the last laptop payment ✧
December    ████████████████████        422 €
```

**Loans** can have an interest rate. *Still to pay* is the sum of all payments. *Without future interest* is what you would owe if you paid it all back today.

> **A separate example.** A loan paid back in 12 monthly payments of 100 €, at 6% interest a year. *Still to pay* is 12 × 100 = 1.200 €. *Without future interest* is 1.161,89 €: the 38,11 € difference is interest that hasn't built up yet.

You can also pay everything off early, or close a plan because you returned the item.

---

## 11. Goals and the wishlist

Saving for a goal **isn't spending**. The money stays in its account and is marked. One savings account can hold several goals.

There are three kinds:

- **something I want**, with an optional date,
- **emergency fund**, an amount that covers a number of months,
- **a cost once a year**, such as insurance. When you pay it, the goal starts again for the next year.

### Where the money is makes a difference

> **Mika's story, 10 June 2027.** Safe to spend is 1.067 € (see [part 10](#10-installments-and-loans)). Mika saves 50 € for a goal, in one of two ways:

| Mika saves 50 € | Money in everyday accounts | Safe to spend |
|---|---|---|
| marked, but left in the bank account | unchanged, 1.089 € | 1.067 € → **1.017 €** |
| moved to a savings account | 1.089 € → 1.039 € | 1.067 € → **1.017 €** |

Either way, it is protected from being spent by accident.

### How the numbers are calculated

```
a month you need = what's missing ÷ months left until the date
your pace        = automatic amount a month + what you usually add by hand
finished on      = today + (what's missing ÷ your pace), in whole months
```

> **Mika's story, 10 June 2027.** Mika wants a bike for **600 € by 10 December 2027**. Counting June, there are 7 months left: June, July, August, September, October, November and December.
> - With nothing saved yet: 600 ÷ 7 = 85,714…, rounded up to **85,72 € a month**.
> - After Mika puts in 100 €: 500 € is missing, and 500 ÷ 7 = **71,43 € a month**. The goal is 100 ÷ 600 = 17% done.

**Your pace** looks at how you have actually been saving. Two rules make it fair:

- **The very first amount is left out**, because it is often money you already had, not something you save each month. Its date still marks when you started.
- **Only the last three months count**, so an old habit doesn't hide a new one. Before about three weeks have passed, there is no pace yet.

```
pace = automatic amount a month
     + (what you added by hand after the first time, in the last 90 days
        ÷ months since the first time, at most 3)
```

> **A separate example.** A goal of **600 €, without a date**, nothing automatic.
>
> | Date | Put in | Saved so far | Counted for the pace | Time since the first time | Pace | Missing | Finished around |
> |---|---:|---:|---:|---:|---:|---:|---|
> | 10 January | 200 € | 200 € | 0 €, it's the first | 0 | none yet | 400 € | – |
> | 10 February | 40 € | 240 € | 40 € | 31 days | 40 × 30,4 ÷ 31 = **39,23 €** | 360 € | 360 ÷ 39,23 = 9,2 → 10 months: **10 December** |
> | 10 March | 40 € | 280 € | 40 + 40 = 80 € | 59 days | 80 × 30,4 ÷ 59 = **41,22 €** | 320 € | 320 ÷ 41,22 = 7,8 → 8 months: **10 November** |
>
> A month is counted as 30,4 days, so "× 30,4 ÷ days" turns the amount into a monthly one. The months until the end are rounded up. The 200 € still counts as *saved*: it is only left out of the *pace*.

The **emergency fund** multiplies your typical month of *needs* by the number of months. If your costs change, so does the target.

> **Mika's story, 10 June 2027.** Mika's needs (rent, groceries, bus, phone) were 565 € in March, 570 € in April and 590 € in May. The middle one is 570 €, so an emergency fund for three months is 3 × 570 = **1.710 €**.

### Saving without thinking about it

- **On the first day of each month,** or **each time a certain income arrives**, a fixed amount is set aside.
- **Round-ups.** Each purchase is rounded up to the next 1, 5 or 10 €, and the difference is added to one goal every Monday.

> **A separate example.** Round-ups to the next whole euro. During one week someone pays 3,60 €, 12,20 € and 5,00 €. Rounded up, they are 4, 13 and 5 €, so the differences are 0,40 + 0,80 + 0 = **1,20 €**, added to the goal on the next Monday.

**It stops once the goal is reached.** Automatic saving only ever fills a goal up to its target: the last amount is just what's still missing, and after that nothing more is set aside, so nothing more is kept away from safe to spend either. The bell tells you the goal is complete and that its automatic saving has stopped. If you take money out of it later, it fills up again from the next time on; the months (or weeks) it was full aren't added afterwards. A yearly cost starts saving again as soon as you pay it, and the bell rings again when it's full next year.

> **A separate example.** A trip of 200 € with 80 € on the first day of each month: 80 € in February, 80 € in March, then only **40 €** in April, and nothing in May. Safe to spend keeps 80 € aside for the next first of the month while the trip still needs that much, then 40 €, then nothing.

*What if I saved more?* is a slider for trying things out. It also shows how much sooner you would be done without certain subscriptions. Nothing is saved.

When you buy the thing, open the goal, fill in **buy it** and press **got it!** (for an emergency fund or a yearly cost: **use it**, then **paid**). The purchase is added to your spending and the goal closes (a yearly cost starts over for next year; an emergency fund only loses what you used). What was marked beyond the price is free again. The purchase is paid with money you set aside earlier, so it never counts as that day's everyday spending: “left for today” in [make it last](#14-make-it-last) stays as it was.

**The wishlist** is for things you aren't sure about. Yukidama asks again after a time you choose. Then you turn the wish into a goal, or forget it.

---

## 12. Charts and reviews

At the top you choose the time: this month, 3, 6 or 12 months, this year, or your own months. Charts only count what has happened up to today. Transfers and balance corrections never appear as income or spending.

> **Mika's story, 10 June 2027.** Three full months (March, April, May) and the first 10 days of June. Every month: the 900 € salary on the 27th, and 422 € of fixed costs (rent 400, MusicBox 12, phone 10). Everything else is in [part 20](#20-all-of-mikas-purchases). In June, only the rent has been paid so far; MusicBox and the phone come on the 15th and 20th, and the salary on the 27th.

This is Mika's history:

| | March | April | May | June, to the 10th |
|---|---:|---:|---:|---:|
| came in | 900 € | 900 € | 900 € | 0 € |
| spent | 662 € | 642 € | 727 € | 580 € |
| **kept** | **238 €** | **258 €** | **173 €** | **−580 €** |
| of the spending: fixed | 422 € | 422 € | 422 € | 400 € |
| of the spending: flexible | 240 € | 220 € | 305 € | 180 € |
| part of income kept | 26% | 29% | 19% | – |

Don't be alarmed by June. The salary comes on the 27th, so every current month looks bad until payday.

### Income and spending

Two columns per month: what came in and what was spent. *Kept* is the difference.

### How much of your income you keep

```
kept ÷ came in          May: 173 ÷ 900 = 19%
```

Months without income are left out, because there is nothing to divide by.

### Fixed and flexible costs

**Fixed** is everything that was paid through a repeating payment or an installment. **Flexible** is all other spending, and it is the part you can change today. Mika's fixed costs are the same each month; May was more expensive only because of flexible spending.

A rent that you typed in by hand, or imported before the plan existed, counts as flexible here.

### Where it went

Each category with its amount, its share of all spending, and the change against the stretch just before, which has the same number of months.

With *this month* chosen on 10 June, June so far is compared with all of May. Shares: 400 ÷ 580 = 69%, 100 ÷ 580 = 17%, 80 ÷ 580 = 14%. Changes: eating out was 80 € in May, so 100 € is +25%; groceries were 160 €, so 80 € is −50%.

```
June, to the 10th
home         ████████████████████████████████  400 €   69%    0%
eating out   ████████                          100 €   17%   +25%
groceries    ██████                             80 €   14%   −50%
```

Groceries fell by 50% only because ten days of June are compared with all of May. Eating out has **already** passed the whole of May. For a fair comparison, look at a finished month.

### Day by day

A line that adds up your spending through the month, beside last month and the average of the last three.

```
 €                                      this month on day 10:   580
600 |                                   last month on day 10:   500
500 |              ┌──▪▪▪               your average:           503
400 |              │
300 |              │  ← the rent on the 8th
200 |              │
100 |   ▪▪▪▪▪▪▪▪▪▪▪┘
  0 +---------------------
     1    3    5    7   10
```

This is the best chart for a month that isn't over, because it compares equal days. By day 10 of each month, Mika had spent:

| March | April | May | Average | June |
|---:|---:|---:|---:|---:|
| 540 € | 470 € | 500 € | (540 + 470 + 500) ÷ 3 = 503,33 € | 580 € |

June is 77 € above average. Almost all of it is eating out: 100 € so far, against about 23 € by day 10 in the months before. Groceries are a little higher too, but there were no bus tickets or shoes this time, which evens out.

### Where the money goes

Income on the left flows to the categories on the right. The end of the flow is what you **kept**. If you spent more than came in, the difference appears on the left as *from savings*. Small categories are combined as *everything else*.

### Net worth

```
net worth = accounts included in your total − credit card debt − installments and loans still owed
```

It is worked out for the end of each month:

```
end of March    1.238 €   ████████████
end of April    1.496 €   ███████████████
end of May      1.669 €   █████████████████
10 June         1.089 €   ███████████
```

Mika has no debts, so net worth is simply the bank and the wallet together. Each month it moves by what was kept: 1.238 + 258 = 1.496 €, 1.496 + 173 = 1.669 €, and 1.669 − 580 = 1.089 € on 10 June. This is the clearest sign of whether things are improving over time.

### The rest of the page

- **One category over time:** one column per month.
- **The calendar:** the darker a day, the more was spent, compared with the other days of that month. A snowflake is a day without spending.
- **Who gets the most** and **tags:** the eight highest.

### Month in review

> **Mika's story, May 2027.** 727 € spent, 85 € more than April's 642 €. The biggest change was eating out: 80 € against 45 € in April, so +35 €. The biggest purchase that wasn't a repeating payment was 40 € at Market. Mika spent something on 9 of May's 31 days, so 22 days were without spending. The tip: *eating out went 20 € over its budget* (80 € spent, 60 € budget). *Maybe the limit is too low?*

Repeating payments don't count for "days without spending" and "biggest purchase", since they aren't decisions of the day. The **year in review** does the same for twelve months; its typical month is again a median.

---

## 13. Look ahead

This page draws your everyday money, day by day, into the future.

```
balance on a day = everyday money now
                 + planned income − planned payments, each on its day
                 − your usual everyday spending × (days from now ÷ 30,4)
```

Your usual spending is the median from [part 7](#your-usual-month), and 30,4 is the length of an average month. Purchases by card leave on the day the card's bill is paid.

**With a "make it last" plan** ([part 14](#14-make-it-last)), the line is your *living money*, counted exactly the way the plan counts it, so both pages run out on the same day:

- your pocket *just for you* isn't in it. That money is yours to spend, so it can't also carry you further. Income into the pocket and payments from it aren't in it either, and money moved into it counts as going out;
- money set aside for goals isn't in it, and automatic saving for goals goes out on its day;
- everyday spending is the plan's daily amount, today included (less what you already spent today).

A note under the chart says what was left out. The month to come and "can I afford it?" count the same way.

### Mika on 10 June

> **Mika's story, 10 June 2027.** Mika has **1.089 €** in the bank and wallet. Still to come: MusicBox 12 € (15 June), phone 10 € (20 June), salary 900 € (27 June), then rent 400 € (8 July), and so on each month. Mika's usual everyday spending is **240 €** a month ([part 7](#your-usual-month)). The cheapest of the last three months was April (220 €), the most expensive May (305 €).

```
 €
1.900 |                      ╭╲
1.700 |                      │  ╲__
1.500 |                      │     ╲
1.300 |                      │      ╲___        ← rent on 8 July
1.100 | ▪___                 │          ╲__
  900 |      ╲______________╱   ← lowest: 940,68 € on 26 June
      +-------------------------------------
       10 June      20      27    30    10 July
```

The lowest point is 26 June, the day before the salary, 16 days from now. Usual spending for 16 days is 240 × 16 ÷ 30,4 = 126,32 €. So: 1.089 − 22 (MusicBox and phone) − 126,32 = **940,68 €**.

- **The dashed line** contains only what is planned, without everyday spending.
- **The shaded area** shows how it would go if every month were like your cheapest or your most expensive of the last three. On 10 July, 30 days from now, the planned money is 1.089 − 22 + 900 − 400 = 1.567 €. Take off 30 days at May's 305 € (301 €) or April's 220 € (217 €): between **1.266 €** and **1.350 €**.
- **A warning** appears if the expected line falls below zero, and names the largest payments of the week before. The home page shows it too, for this month and the next.

### A month to come

For Mika's July: 900 € salary − 422 € fixed costs − 240 € usual spending = **238 € left**. Transfers to savings and automatic goals are taken off as well.

### Can I afford it?

Type a price, and optionally a number of payments. Nothing is saved.

> **Mika's story, 10 June 2027.** Safe to spend is **1.067 €**, the lowest point ahead is **940,68 €** on 26 June, and a usual month is 240 €. A purchase today lowers both numbers by its price; in payments, only the first one falls before the lowest point.

| Price | Safe to spend after | Lowest point after | Answer |
|---|---:|---:|---|
| 100 € | 967 € | 840,68 € | yes, that fits |
| 900 € | 167 € | 40,68 € | possible, but tight |
| 1.500 € | −433 € | −559,32 € | not right now |
| 900 € in 6 payments | 917 € | 790,68 € | yes, that fits |

- **Not right now:** your money would fall below zero because of it.
- **Tight:** the first payment is more than what is safe to spend, or the lowest point is under a quarter of a usual month (here 60 €).
- **Yes:** everything else.

It also shows how much later your goals would be reached.

### What to pay off first

If you have several debts, this compares two ways of using extra money. Both pay the minimum on every debt first.

> **A separate example.** Three debts: a credit card with 600 € at 20% interest a year (minimum 30 € a month), a sofa with 300 € at 0% (minimum 50 €), and a loan of 2.000 € at 6% (minimum 60 €). On top of the minimums, there are 50 € extra a month.

| Way of paying | Debt-free after | Interest paid |
|---|---:|---:|
| only the minimum payments | 23 months | 227,74 € |
| smallest first | 17 months | 160,89 € |
| highest interest first | 17 months | 152,50 € |

*Highest interest first* costs the least. *Smallest first* finishes the sofa after 3 months instead of 6, which many people find encouraging.

---

## 14. Make it last

"Safe to spend" suits someone with a regular salary. If you live off a scholarship or savings, the question is different: *how much can I spend freely, and still have enough until a certain date?*

You enter that date, whether the next money could come late, and what you spend on living in a month (without rent, subscriptions and installments, which are already known). That amount can be typed, taken from your budgets, or be your usual month.

```
a day for living = monthly amount × 12 ÷ 365

free to spend    = living money now
                 + income still to come
                 − bills until the date
                 − living, every day until the date
                 − automatic saving for goals in those accounts
```

### Example

> **A separate example**, not Mika. A student has **4.000 €** on 1 March, and it has to last until **1 September**: that is 184 days. The family sends **200 €** on the 10th of each month and the rent is **400 €** on the 16th, so from March to August there are six of each. Living (food, transport, small things) costs about **300 €** a month, which is 300 × 12 ÷ 365 = **9,86 € a day**.

| | |
|---|---:|
| living money now | 4.000,00 € |
| income: 6 × 200 € | + 1.200,00 € |
| rent: 6 × 400 € | − 2.400,00 € |
| living: 184 days × 9,86 € | − 1.814,24 € |
| **free to spend** | **985,76 €** |

If nothing extra is spent, the money lasts until 29 October.

### How it reacts

Each row changes one thing in the student's example above, which starts at 985,76 € free.

| Change | Free to spend | Why |
|---|---:|---|
| 6 € groceries today | 985,76 € | within today's 9,86 €, so already planned |
| 400 € a month for living | 380,40 € | about 100 € more, for six months |
| the next money could come 4 weeks late | 509,68 € | 28 more days, one more rent, one more 200 € |
| starting with 3.000 € | 14,24 € **missing** | it runs out after 29 August. Spending at most 9,78 € a day would be enough |

Every day on which you spend less than the daily amount adds the difference to what is free.

**Money that comes late can't be spent early.** Suppose the family didn't send 200 € a month, but 1.500 € once, on 1 August. At the end, 4.000 + 1.500 − 2.400 − 1.814,24 = 1.285,76 € would be left over. But look at 31 July, the day before it arrives: 4.000 − 5 rents (2.000) − 153 days of living (1.508,58) = **491,42 €**. That is all the student may spend now, because otherwise the money runs out before August. Yukidama always uses the lowest point, not the end.

### A pocket just for you

You can keep a separate pocket for treats and hobbies. Nothing changes at your bank; it is a second account in Yukidama that is part of the first.

Each income and each payment can be switched between *living* and *just for me*. When you buy something for yourself, choose the pocket as the account.

```
free to spend = what's in your pocket (after its bills) + living money you don't need
```

In the student's example, moving 100 € of the 985,76 € spare money into the pocket changes nothing in total: 885,76 € spare + 100 € in the pocket = 985,76 €. Moving money is optional and only helps to keep the two apart.

While a plan is active, the home page shows *free to spend* in place of *safe to spend*, and "can I afford it?" uses the plan too. It pays from your pocket first, and only what the pocket can't pay comes out of the living money. So something the pocket covers doesn't change the date your living money lasts until, and the page says so. In payments, each payment comes out on its own day: the pocket pays the first ones, the living money the rest.

The date can also stay the same for a bigger purchase: if a large payment is due on the day after, the money runs out on that day either way.

---

## 15. One action, every number

This table brings everything together.

> **Mika's story, 10 June 2027.** Mika has **1.089 €** in the bank and wallet, and no debts. June's rent is paid. Still to come before the salary on 27 June: MusicBox 12 € (15th) and the phone 10 € (20th). So:
> - safe to spend = 1.089 − 22 = **1.067 €**, counted until 26 June,
> - June's spending so far: **580 €**,
> - the groceries budget has 205 € this month, with 80 € spent: **125 € left**,
> - the lowest point ahead is **940,68 €** on 26 June ([part 13](#13-look-ahead)).

Each row does **one** thing to this same starting point, and nothing else. Bold numbers have changed.

| Action | Safe to spend | Spent in June | Groceries left | Net worth | Lowest point ahead |
|---|---:|---:|---:|---:|---:|
| *starting point* | 1.067 € | 580 € | 125 € | 1.089 € | 940,68 € |
| 50 € groceries, from the bank | **1.017 €** | **630 €** | **75 €** | **1.039 €** | **890,68 €** |
| 50 € groceries, by credit card | **1.017 €** | **630 €** | **75 €** | **1.039 €** | 940,68 € |
| the same 50 €, split: 30 groceries, 20 home | **1.017 €** | **630 €** | **95 €** | **1.039 €** | **890,68 €** |
| 50 € groceries written down for 20 June | **1.017 €** | **630 €** | **75 €** | 1.089 € | **890,68 €** |
| 50 € groceries written down for 29 June | 1.067 € | **630 €** | **75 €** | 1.089 € | 940,68 € |
| a refund of 20 € for groceries | **1.087 €** | **560 €** | **145 €** | **1.109 €** | **960,68 €** |
| 50 € moved from the bank to the wallet | 1.067 € | 580 € | 125 € | 1.089 € | 940,68 € |
| 50 € moved to savings | **1.017 €** | 580 € | 125 € | 1.089 € | **890,68 €** |
| 50 € marked for a goal, left in the bank | **1.017 €** | 580 € | 125 € | 1.089 € | 940,68 € |
| a gift of 50 € arrives | **1.117 €** | 580 € | 125 € | **1.139 €** | **990,68 €** |
| a new subscription, 15 € on the 25th | **1.052 €** | 580 € | 125 € | 1.089 € | **925,68 €** |
| the 10 € phone bill is ticked as paid | 1.067 € | **590 €** | 125 € | **1.079 €** | 940,68 € |
| a 600 € laptop in 6 payments, from 15 June | **967 €** | 580 € | 125 € | **489 €** | **840,68 €** |
| a forgotten 500 € bill from May is added | **567 €** | 580 € | 125 € | **589 €** | **440,68 €** |
| the wallet is corrected by +7 € | **1.074 €** | 580 € | 125 € | **1.096 €** | **947,68 €** |

What to take from it:

- **Transfers** between everyday accounts change nothing. A transfer to savings leaves you equally rich, with less to spend.
- **A card purchase** counts at once everywhere, except in the bank balance and the look ahead, where it waits for the bill. Here the bill comes after the lowest point.
- **A planned purchase after payday** doesn't touch "safe to spend", which only reaches to the 26th. It does count in June's spending and budget.
- **Ticking a bill** changes "spent" and "net worth", but not what is safe to spend.
- **Changing the past works.** The bill from May lowers today's money, but not June's spending. The usual month stays at 240 €, thanks to the median.

### What if you only change a category?

Suppose you move a 40 € purchase from *no category* to *groceries*. Balance, safe to spend, total spending and net worth stay the same. What changes: the groceries budget, *where it went*, *one category over time*, the needs and wants, the hints, the emergency fund's target, and the category suggested next time.

---

## 16. Everything else

- **The bell** reports payments due within 2 days, overdue payments, free trials about to end, budgets at 80% and 100%, everyday money that might run low within 21 days, finished goals, and a month that has ended. You can switch each one off under *reminders*. To tidy it up, press × on one or *clear all*: they don't come back while they're still true, only something new rings again.
- **Notifications.** Once a day, at the hour you pick, the reminders can pop up as a notification on your computer or phone, even when Yukidama is closed. Go to *reminders* and press *turn them on here* in each browser you want them in (Chrome, Edge, Firefox or Safari; on an iPhone, add Yukidama to the home screen first). The site has to be on `https`, or opened as `localhost` on the same computer. They contain no amounts unless you allow it. You can also use the ntfy app instead.
- **Calendar.** A private address shows your payments in Google Calendar, Apple Calendar or Thunderbird.
- **Hiding amounts.** Press `H` or the eye when somebody is looking.
- **Other currencies.** Accounts and subscriptions can be in another currency. A transaction is converted at that day's rate from the European Central Bank, or at your own rate. A new rate doesn't change what you already added; the balance of a foreign account does follow the current rate.
- **On your phone.** You can add the site to your home screen. It needs a connection.
- **Your data.** You can download all transactions as a table, or everything as a zip that another Yukidama can read. The server makes a daily backup and keeps the last seven; photos of receipts aren't part of it.
- **Starting over.** Under *settings → start over* you can clear everything you've put in (accounts, transactions, the trash, plans, budgets, goals, categories, rules, receipt photos) and keep your account. Your password, where you're logged in, your API keys and where reminders go stay as they are. Afterwards Kutup shows the welcome screen again, like the first day. You type your password and your username, and it can't be undone, so download your data first if you want a copy.
- **Leaving.** Under *settings → delete my account* you can remove your account and everything in it, receipt photos too. You type your password and your username, and it can't be undone, so download your data first if you want a copy. The server's daily backups still hold it for up to seven days. Whoever runs the site can't delete their own account this way: they delete the data folder instead.
- **API keys** let a phone shortcut or a script add spending. See the [README](README.md).
- **An AI** can connect with an API key too, a local one or an online one, if the owner of the site turned that on. It sees the same numbers as you, and with a key that can write it can import a bank file you give it (and sort the rows into categories), add, change and delete things (transactions, goals, categories, repeating payments), mark payments, set budgets and put money in goals. Transactions it deletes go to the trash, so you can bring them back. See the [README](README.md#connecting-an-ai-mcp).
- **Several people** can use one Yukidama. Nobody sees another person's numbers, not even an admin. The admin decides whether registration is closed, by invitation, or open, and can change this at any time.
- **Automatic things catch up.** If the server was off, automatic payments, goals and round-ups are added when it starts again, with their proper dates.

---

## 17. Reference: every number on every page

### Home

| Number | How it is calculated |
|---|---|
| safe to spend | everyday money − card debt − unpaid bills before the next income − spending written down until then − money marked for goals ([part 4](#4-safe-to-spend)) |
| about … a day | safe to spend ÷ days until the next income, never below zero |
| free to spend (with a plan) | [part 14](#14-make-it-last) |
| left for today (with a plan) | the daily amount − today's everyday spending |
| came in / spent | all income / all spending dated in this month, including later days already written down |
| kept | came in − spent |
| still to pay | the next unpaid payments of this month, and overdue ones |
| budgets | the five closest to their limit, bills to come included |
| altogether | accounts in your total − installments and loans |

### This month

| Number | How it is calculated |
|---|---|
| 2 of 5 paid | payments ticked, of all that weren't skipped |
| left to pay | what is still open, partly paid ones with the rest |
| leaves your bank account | payments of this month, without those on a credit card and without transfers between everyday accounts |

### Budgets

| Number | How it is calculated |
|---|---|
| available | limit + what was carried over |
| left / over | available − spent, refunds taken off |
| striped part | unpaid repeating payments of this month in that category |
| a day | (left − striped part) ÷ days left, today included |
| position of the paw | days passed ÷ days in the month |
| in your budgets | the sum of all category budgets; a subcategory inside a budgeted category isn't added twice |
| suggested limit | median of the last three months, rounded up to the next 5 € |

### Repeating and installments

| Number | How it is calculated |
|---|---|
| a month | amount × times per year ÷ 12 |
| +18% since … | the current price against the first |
| still to pay | the sum of all open payments |
| without future interest | each open payment reduced by the interest that hasn't built up yet |
| more than paying at once | all payments together − the price you entered |
| already promised | installments, bills and subscriptions due in that month |

### Goals

| Number | How it is calculated |
|---|---|
| % | saved ÷ target |
| … a month gets you there | what's missing ÷ months left, rounded up to the cent |
| you save about … a month | automatic amount + what you added by hand after the first time, in the last 90 days, ÷ months since the first time (at most 3) |
| you'll have it around | what's missing ÷ that pace, rounded up to whole months |
| emergency fund target | median month of needs × number of months |

### Accounts

| Number | How it is calculated |
|---|---|
| balance | [part 2](#how-a-balance-is-calculated) |
| your bank shows | the account and its pockets together |
| this bill | what was owed on the card on the closing day, minus what you paid since |
| next bill, so far | owed on the card − the open bill |
| free on the card | credit limit − owed − installments still to come on it |

### Charts

| Number | How it is calculated |
|---|---|
| kept | came in − spent, up to today |
| share | the category ÷ all spending of that time |
| change since the stretch before | against the same number of months just before; left out if your data doesn't reach back that far |
| day by day, your average | the average of the three months before, on the same day |
| fixed / flexible | paid through a plan / everything else |
| part of income kept | kept ÷ came in, only for months with income |
| net worth | what you own − what you owe, at the end of each month |
| calendar colour | four shades, by comparing the day with the month's other days |

### Look ahead

| Number | How it is calculated |
|---|---|
| expected line | everyday money + planned income − planned payments − usual spending (with a plan: the living money, as in part 14) |
| dashed line | the same, without usual spending |
| shaded area | with your cheapest and your most expensive of the last three months |
| the least you'll have | the lowest day of the expected line |
| left (a month to come) | income − fixed costs − to savings − automatic goals − usual spending |

---

## 18. Why does it say that?

**Safe to spend is much lower than my bank balance.**
Open *how Kutup counts*. Usually it is the rent or a card bill that hasn't been paid yet, or money marked for a goal.

**Safe to spend is negative on payday.**
Your income isn't ticked yet. Do it under *this month*.

**It still dropped, though I only moved money.**
You moved it to an account that isn't marked as everyday, such as savings.

**A payment is there twice.**
An automatic payment was added by Yukidama and also came from the bank file, with a different amount or more than 3 days apart. Delete one and correct the plan.

**My balance is wrong after an import.**
Check the opening day. If you typed today's balance but set an earlier day, everything since then is subtracted a second time. Set the opening day to today, or type the balance you had on that earlier day.

**A category has no "change" in the charts.**
There was no spending in it before, or your data doesn't reach back far enough.

**It says that it is still learning.**
There isn't one complete month of data yet. Import older statements or wait.

**A month looks terrible.**
If it is the current one, your income may still be missing. If it is an old one, look for transfers that were added as spending.

**Home and charts show different spending for this month.**
Home includes purchases written down for later this month. The charts stop at today.

**A shop I visit weekly isn't suggested as a repeating payment.**
The gaps have to be regular *and* the amounts similar. See [part 7](#how-repeating-payments-are-discovered).

---

## 19. A routine that works

**The first day (about 20 minutes)**

1. Add your accounts with what is in them today.
2. Add your income, rent, bills and subscriptions under *repeating*, and anything you are paying off under *installments*.
3. Import the last two or three months from your bank.
4. Give the uncategorised purchases a category, shop by shop, using *select all* and rules.
5. Living off a scholarship or savings? Set up *make it last*.

**Every day (a few seconds)**

- Add what you buy, or import a bank file once a week instead.
- Look at one number: *safe to spend*, or *free to spend*.

**Every week (5 minutes)**

- Tick what was paid or came in under *this month*.
- See whether any budget bar is ahead of its paw.

**Every month (15 minutes)**

- Read the month in review.
- Compare the balances with your bank and correct them if needed.
- Change a budget that was wrong twice in a row. A budget should describe a life you can actually live.

**In the first month, set no budgets, or only one.** Watch what you really spend, then let Yukidama suggest the limits.

---

## 20. All of Mika's purchases

Every month also has the rent (400 € on the 8th), MusicBox (12 € on the 15th), the phone (10 € on the 20th) and the salary (900 € on the 27th). Pizza and coffee are paid from the wallet, everything else from the bank. On the 27th, Mika moves 100 € from the bank to the wallet; that is a transfer, so it changes none of the figures.

| | March | April | May | June, to the 10th |
|---|---|---|---|---|
| Market (groceries) | 30 € on the 1st; 35 € on the 10th, 20th, 27th | 35 € on the 8th, 15th, 20th, 27th | 40 € on the 8th, 15th, 20th, 27th | 40 € on the 3rd, 9th |
| Pizzeria (eating out) | 15 € on the 10th, 20th | 15 € on the 10th, 17th, 24th | 20 € on the 2nd, 9th, 16th, 23rd | 20 € on the 1st, 3rd, 5th, 7th, 9th |
| Bus (transport) | 20 € on the 2nd | 20 € on the 8th | 20 € on the 8th | – |
| Cafe (coffee) | 15 € on the 20th | 15 € on the 15th | 15 € on the 15th | – |
| other | shoes 60 € on the 4th, 20 € back on the 5th | – | gift 30 € on the 12th | – |
| **everyday spending** | **240 €** | **220 €** | **305 €** | **180 €** |
| **with rent, music, phone** | **662 €** | **642 €** | **727 €** | **580 €** |

Examples marked **a separate example** aren't part of this story.
