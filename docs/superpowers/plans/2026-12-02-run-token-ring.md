# Run Token Ring Implementation Plan

**Goal:** Replace only the CeCeMate composer context ring with current-run token consumption.

**Architecture:** Reuse owner-scoped existing run reads. Poll the newest execution run every three seconds while running, refresh on lifecycle transitions, and retain terminal usage. The backend run list already filters thread maintenance operations. Use a fixed 3,000,000-token ring scale, without showing its denominator or percentage.

**Scope:** Frontend only. Blue ring, Chinese hover with input/output/total tokens. No new header statistics, backend changes, commits or pushes. Preserve unrelated working changes.

## Steps
- [x] Add regression coverage in the existing token usage suite for run selection, unavailable metrics and bounded progress.
- [x] Implement owner/thread-fenced run usage queries with cancellation and transition refreshes. Clear the previous run during new submission and retain the last valid response on read failure.
- [x] Replace the composer ring hover and update topic documentation.
- [x] Run focused tests, type checking, formatting and lint. Review polling termination and rapid thread switches.

## Review focus
New submissions must not display the previous run. Thread/account switches must not share cached data. Terminal status must settle before polling stops. Missing statistics must remain unavailable. Fixed ring scale must not affect server budgets.

## Verification results

25 focused tests passed. TypeScript passed. Scoped ESLint passed with two pre-existing hook-dependency warnings. Prettier and diff whitespace checks passed. Independent review findings on stream recovery, rejected admission and failed settlement reads were addressed and covered by regression tests. Final review also covered a rejected submission whose prior run remained active during settlement; later terminal polling now restores its counters. No backend changes, commits or pushes performed.
