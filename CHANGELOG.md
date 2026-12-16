# Changelog

All notable changes to tr-api are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/).

## [0.2.0] - 2026-12-16

First tagged release since the project matured well past the ancient
`pre-docs-feature-2026-05-28` tag. Rolls up everything that shipped on
`main` into one visible version.

### Added
- v2 web login (push-approval); v1 is deprecated and gated behind `--v1`.
- `snapshot_full()` — names + live prices for every position in one WebSocket.
- Documents: bulk PDF download (`docs list` / `docs download`), per-document
  unique filenames (`date_ISIN_name_description_code`), monthly bucketing.
- `timeline_detail` (timelineDetailV2 + `extract_documents`), `activity_log`
  (timelineActivityLog), `transactions` paginated fetches.
- `accounts` (accountPairs, `secAccNo` on `compact_portfolio_by_type`),
  `savings_plans`, `watchlist`, `alarms`.
- `refresh_session()` — pytr-style silent session keepalive.
- `savings` and `instrument-history` CLI commands.
- Operational logging (`tr_api.logconfig`).

### Changed
- `batch_fetch` returns partial results on idle/timeout instead of failing the
  whole batch; idle timeout raised 8s -> 20s for fuller price coverage.
- Bond ticker prices divided by 100; `compactPortfolioByType` flattened when the
  flat portfolio is empty.

### Security
- Atomic `0600` cookie writes, `0700` profile dir, error bodies redacted.
