# KENN AUTO CLIP — Production package (no Google Drive / no backup)

## Required GitHub Actions secrets

- `YOUTUBE_API_KEY`
- `YOUTUBE_COOKIES` (Netscape cookies.txt contents)
- `GEMINI_API_KEY`
- `TELEGRAM_API_ID`
- `TELEGRAM_API_HASH`
- `TELEGRAM_SESSION`

Google OAuth secrets are not used by this package.

## Install

Copy the files and folders in this package into the repository root, replacing the existing `processor.py`, `requirements.txt`, and old queue/Drive workflows. Add `.github/workflows/production.yml`.

## Cloudflare Worker

Replace the Worker code with `cloudflare_worker.js`. Keep the `KENN_LIVE_STATE` KV binding. Set Worker secrets `YOUTUBE_API_KEY` and `GITHUB_TOKEN`. Keep Cron Trigger `*/5 * * * *`.

The GitHub token needs Actions: Read and write on this repository. Workflow dispatch uses `production.yml` on `main`.

## Important engineering limits

- GitHub-hosted Actions jobs have a hard 6-hour maximum. The recorder stops after 5h30m, but processing must also finish before the runner is forcibly stopped. This code cannot extend the 6-hour limit.
- There is no Google Drive, no backup, and no cross-runner persistence. If GitHub kills the runner before local batches are processed and sent, those local files are lost.
- FFmpeg's segment muxer rotates by estimated duration, not exact byte size. The selected stream bitrate is used to estimate a segment near 2 GiB; variable bitrate can make real segment sizes smaller or larger.
- The Gemini request uploads the batch's compressed audio and sparse contact sheets. Model output, API quotas, upload limits, and processing time must be tested on a real 2 GiB batch before unattended use.
- The processor sends one 2–4 minute clip per successfully processed batch. A failed AI/Telegram step retains the local source for retry only within the current runner; no backup is made.
- This package is a production-oriented first integration, not yet proven by a complete live 5h30m end-to-end run.
