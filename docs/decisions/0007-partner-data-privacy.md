# 0007: What the logistics partner may see, and how customers stay unidentifiable

- **Status:** accepted
- **Date:** 2026-12-22

## Context
A logistics partner wants to know how well deliveries go, by customer state and product category, refreshed
daily. It has no need to know who the customers are, so it must not be able to find out.

Removing names is not enough. A person can also be found by **singling out**: if only one order went to a small
state, for a rare product, in a certain week, then anyone who knows that much about the buyer has found their order.
The original Olist data is public on the internet, which makes this easier: exact dates or amounts in our data
could be looked up there.

## Decision
**What the partner gets.** Two read-only views, for delivered orders only:
1. **A monthly summary** per state, product category and month of purchase.
2. **A list of deliveries** with the state, category, month, whether it was on time, and a range of days (such as "4-7").

**What is never included:** names (we hold none), customer or order numbers, postal codes, cities, coordinates,
exact dates, exact amounts per order, sellers, and anything from reviews.

**Small groups are left out.** A group (one state, category and month) appears only if it has at least 10 orders
**and** at least 10 different customers. Orders alone are not enough: one customer could have placed all 10.
The list of deliveries follows the same rule; otherwise the partner could count its rows and rebuild every group we hid.

**The delivery key is a code, not a number we use.** So that the partner can recognise a row from one day to the
next, each has a key made by a one-way calculation from the order number, the category and a secret. Without the
secret nobody can recompute it, even with the public Olist data. The secret is kept outside the code. We
could still link a key to an order ourselves, so in legal terms this is **pseudonymised** data, not anonymous data.

**Each partner sees only what it is entitled to.** A table lists which partner may see which states, and whether
it may see the delivery key. The database applies this to every query. A partner without an entry sees nothing.

**Nothing is sent.** The partner reads our live views from its own account. We can end access at once, but we
can't take back what it has already copied.

## Why months and not weeks
Smaller periods make smaller groups, and more of them must be hidden. Measured on the Olist files, orders placed
up to 2018-01-17:

| | Weekly | Monthly |
|---|---|---|
| Groups in total | 14,666 | 6,924 |
| Groups that may be shown | 960 | 1,035 |
| Orders that may be shown | 40% | 69% |
| States that appear | 10 | 14 |

(An order with two categories counts once in each.) Weekly shows trends sooner; monthly lets the partner see
far more of the business. We chose monthly. In the warehouse, which on that day did not yet know about later deliveries,
the monthly rule shows 976 of 6,563 groups, 13 states and 30,940 of 44,851 rows (69%).

Ranges instead of exact days matter as much. Within the published monthly rows, 7,192 of 33,249 (22%) would be the
only one of their kind with exact days, against 737 (2%) with ranges.

## What risk remains
- **Some rows are still one of a kind** (the 2% above). Someone who already knows a buyer's state, category, month
  and delivery time could pick out that row. They would learn only whether it was on time.
- **Comparing two days.** The views change daily. When a group grows by one order, the partner can work out that order's
  range of days and whether it was late, but not whose it was.
- **Groups with one answer.** If all orders in a group were late, everyone in it is known to have been late.
- **People holding the secret.** The secret also appears in Snowflake's query history and in local build files.
  Our administrators, and the roles that run the build, could see it. They can already see the orders themselves.
- **The contract with the partner** should forbid trying to identify people and combining this data with other data
  to do so. Technology can't enforce that. This record describes the design and is not legal advice.

## Technical choices
- **Policies are part of the `CREATE VIEW` statement.** dbt replaces the views every day, and a replaced view loses
  its policies. dbt-snowflake can attach the row access policy inline but not a mask, so a macro
  (`get_persist_docs_column_list`) adds it to the column list. View and mask appear in one step, so there is
  no moment when the key is unmasked, as there would be with a post-hook.
- **Policies check the account, not the role.** In a consumer account Snowflake returns no role name.
- **TRANSFORMER is on the entitlements list.** Policies also bind a view's owner. Without the entry, the tests
  would check zero rows and pass.
- **Policies and entitlements belong to SYSADMIN** in `SHARE.GOVERNANCE`: the role that builds the data can't change who sees it.
- **A private table under both views** (`int_partner_deliveries`) keeps the secret out of the shared views' code, and
  keeps the data and its `data_as_of` date in step.

## Alternatives considered
- **An unrestricted list of deliveries:** it would undo the small-group rule.
- **A post-hook for the mask:** simpler, but leaves a short unmasked window after every build.
- **Sending files:** copies we can't see or withdraw, and no per-partner filter.
- **Database roles in the share:** Snowflake doesn't allow them when a shared view reads from a second database.

## Consequences
- The partner sees nothing about rare combinations, and small states are mostly missing.
- Changing the secret changes every key, so the partner could no longer match old rows to new ones.
- A dbt-snowflake upgrade could change the macro we override. `assert_partner_policies_attached` fails if so.
- A reader account's queries are billed to us and are not covered by our account's resource monitor, so it gets its own.

## Checked before and after sharing (2026-12-26)
- **Before:** the role `PARTNER_READER` saw only its two states and no keys. A simulated stranger saw nothing.
- **From the partner's side:** the reader account, a separate Snowflake account, saw only its three states.
- **After a daily refresh:** one full `daily_pipeline` run rebuilt both views (31,088 orders in 979 groups). The
  small-group and policy tests passed, and both views were still in the share.
