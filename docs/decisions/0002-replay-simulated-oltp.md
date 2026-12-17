# 0002: Simulate a live shop by replaying Olist one day at a time

- **Status:** accepted
- **Date:** 2026-12-17

## Context
Olist is a static snapshot (orders from 2016-09 to 2018-10), with every order already in its
final state. A static dataset can't exercise the parts of the platform that matter in
an interview: incremental loads, late-arriving updates, slowly changing dimensions and
daily file drops. The order tables need to behave like a live OLTP database, and the reviews
like a daily file feed.

## Decision
- **Initial load + daily replay.** `load_postgres.py` loads the orders placed before a cutoff
  (default 2018-01-01: 45,430 orders) into the Postgres schema `shop` using `COPY`.
  `replay.py --date D` then releases one day: new orders with their customers, items and payments;
  status changes to earlier orders; `landing/reviews/D.csv`; and 0-3 customer address moves.
- **Point-in-time state.** An order's row shows only the events that had happened by the end of D.
  Later timestamps are NULL and the status follows created → approved → shipped → delivered.
  Olist's final statuses that have no timestamp of their own (canceled, unavailable, invoiced, processing)
  take effect on the day of the order's last event.
- **Simulated audit columns.** `created_at` and `updated_at` hold business time (purchase time,
  latest event time, noon for a customer move), not `now()`. A dlt cursor on `updated_at` in Phase 3
  then picks up exactly one day's changes, and the result is reproducible.
- **Safe to re-run, strictly in order.** Inserts and updates use `INSERT ... ON CONFLICT` (Postgres's MERGE),
  and customer moves come from an RNG seeded with the date. Re-running the latest day changes nothing.
  `replay_log` lets a run through only if it is the next day or a re-run of the latest one, because going back
  would undo later status changes and skipping a day would lose its events.
- **Moves are per person.** A move updates every `customer_id` row of a `customer_unique_id`.
  A returning customer's new `customer_id` row inherits their current address.
- **Reviews are files, not tables.** They stay outside Postgres and land as one CSV per day,
  including header-only files on days without reviews, so "no reviews" is not confused with "not run".

## Alternatives considered
- **Load everything at once:** simplest, but there is nothing to load incrementally and no history to track.
- **`now()` for updated_at:** realistic for a live system, but runs aren't reproducible and every
  re-run would look like a change.
- **Logical replication / Debezium CDC:** the real-world answer, but too heavy for a laptop project.
  The `updated_at` cursor is the common, simpler pattern and is easy to explain.
- **Cutoff 2017-01-01:** leaves only 329 orders for the initial load and about 650 days to replay.
  2018-01-01 gives realistic history up front and still leaves about 290 days of replay.

## Consequences
- Downstream loads must be incremental on `updated_at`, and they must handle updates to
  rows they have already loaded (merge on the primary key, not append).
- Deletes never happen in the source, so soft-delete handling is out of scope.
- Olist reviews end on 2018-08-31. Replaying later days writes header-only review files.
- To go back in time, reset and reload: `make reset-pg`, then replay up to the target day.
