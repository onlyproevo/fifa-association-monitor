# FIFA Change of Association monitor

This repository contains the preserved 231-record FIFA baseline and a GitHub Actions workflow for independent retrieval.

## Important safeguards

- Source: `https://jurisprudence.fifa.com/api/fkmpsupport/change-of-association-platform`
- Request: `offset=0&pageSize=500&sort=decisionDate&dir=desc`
- The workflow requires HTTP success, valid JSON, the expected response fields, and `content.length == totalElements`.
- The workflow aborts on connection errors, malformed/incomplete responses, unexpected pagination metadata, or invalid records. A failed run never prints a no-change result and never updates the baseline.
- The original `data/fifa_full_snapshot.json` is the 231-record snapshot through 2026-11-12. It is included unchanged as the starting baseline.
- New/materially changed FIFA records are placed in `data/review_queue.json` and `pending_review.csv`.
- **The API does not establish player gender or current club.** Queue entries are candidates only, not confirmed male-player changes. Manually verify gender (prioritise Transfermarkt); exclude uncertain cases. Verify current club from a reliable current source; use `Unknown` if it cannot be verified.
- Final reporting, after manual verification, must use exactly: `Player | New association | Current club | Date of change | Previous association`. Preserve FIFA's published player names except trimming whitespace, use `nationalityName` / `nationalityCode` and `decisionDate`, and include every entry in `formerMa`.
- Do not report unchanged records or confirmed female players. Do not issue a “no changes” report after a failed or incomplete retrieval.

## First run

The workflow is initially manual-only. In GitHub, open **Actions → FIFA association monitor → Run workflow**. Check the run log and artifact. Only after a successful test should the weekly schedule be enabled. No API key or GitHub secret is required.

## Weekly schedule

GitHub scheduled cron uses UTC. The workflow is intentionally not scheduled until the first manual API test succeeds. When enabled, `0 9 * * 1` runs Monday at 09:00 UTC (09:00 UK in winter; 10:00 UK in summer). Adjust the UTC time seasonally if an exact 09:00 UK run is required.
