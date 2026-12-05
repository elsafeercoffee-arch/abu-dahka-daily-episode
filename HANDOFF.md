# Handoff: state of the comedy channel, Saturday Dec 5 2026, 10:35 Cairo

Written by the outgoing task agent before it expired. Everything here was verified today.

## The one thing blocking everything: the approved TTS model is out for the day

Approved model: `gemini-3.1-flash-tts-preview`.
- quotaId: `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, dimensions model=`gemini-3.1-flash-tts`, location=global.
- All seven Gemini keys return the same 429. retryDelay 85164s from 10:21 Cairo => frees at **10:00:24 Sunday Dec 6**.
- Today only 2 requests were accepted on it before the wall: 05:34 Cairo (dry run) and 10:12:06 (the clip that posted).
- Do not test TTS. Every request counts. Do not render anything on `gemini-3.8-flash-lite-tts` or `gemini-2.5-flash-preview-tts` to "check" something: that is the silent voice switch the owner forbade, and the episode/clip gates hold any video whose voice stamp is not the approved one.

## The plan for Sunday Dec 6, in the owner's order

1. **10:02 voice sample, 3 requests.** `python3 voices.py` in this repo, env: `NARRATOR_VOICE=Charon`, `GEMINI_TTS_MODELS="gemini-3.1-flash-tts-preview"`, `IMAGE_SECRET` from `/downloads/series/probe/whsec.txt`, `CHANNEL=-1005761879850`, `OWNER_ID=6062657045`, `TELEGRAM_BOT_TOKEN` from the vault. It speaks three lines (hag_sayed Charon, om_kareem Kore, kareem Puck). Check `/tmp/voices/tts_model.txt` says `gemini-3.1-flash-tts-preview`; if not, send nothing and report. Then `daily.stt_file` on the output, compare each transcript to its written line, `fusha.check` the three lines, inspect frames, send the video to Main with the voice list. Episodes stay unchanged until the owner approves.
2. **10:15 episode, 1 request.** `POST /repos/elsafeercoffee-arch/abu-dahka-daily-episode/actions/workflows/daily.yml/dispatches`, token in `/tmp/ghtok`, body `{"ref":"main","inputs":{"render_only":"yes"}}`. That renders early so tonight's 21:00 job has the video in hand.
3. **The five clips, 1 request each.** Automatic. Nothing to do.

## Scheduling: GitHub never fires this workflow, our crons do

`joke.yml` has had valid crons on `main` since Dec 4 23:02Z and has **never** received a single schedule event. Proven today: no event at 08:00Z for the 10:00 slot, and a `*/5` probe cron pushed at 08:21Z produced nothing through 08:28Z. `daily.yml`'s own schedule does fire in the same repo, so this is specific to the clip workflow. The probe was removed (c013783) because it would have burned ~290 runs a day.

So the slots are dispatched by our own workers:
- `abu-dahka-bot` cron `5 3,7,8,12 * * *` UTC. Hour 8 (10:05 Cairo) POSTs to `joke.yml/dispatches`. Endpoint `/jcdispatch` (header `x-image-secret`) does the same by hand.
- `abu-dahka-jokes` cron `35 10,13,16,18 * * *` UTC = 12:35, 15:35, 18:35, 20:35 Cairo. Same dispatch, source at `/tmp/jokes_patched.js` (deployed bundle), deploy script `/tmp/deploy_jokes.mjs`.
- The account is at exactly **5 of 5** allowed Cloudflare cron triggers. Adding a sixth fails with error 10072. To free one, merge hours into an existing expression rather than adding a trigger.
- Dispatch times sit 5 minutes after each slot so they land after the TTS reset and inside the slot's window (each slot accepts 10 min before and 60 min after). 20:35 keeps clear of the 20:45-21:30 no-joke window.

## Bot worker facts worth not rediscovering

- `abu-dahka-bot` source `/downloads/series/worker/worker.js`, deploy `/downloads/series/worker/deploy.mjs`. Deploy command needs `CF_TOKEN_FILE`, `BOT_TOKEN_FILE`, `GEMINI_FILE`..`GEMINI7_FILE`, `GROQ_FILE`, `JOKE_KEY_FILE=/tmp/jokekey`, `GITHUB_FILE=/tmp/ghtok`, `WEBHOOK_SECRET_FILE=/downloads/series/probe/whsec.txt`.
- `/qcheck` can return a stale null right after a run; re-read it. The real record is written by `runQualityCheck`.
- The quality check measures a rotating slice of 8 questions, one every 2.5s. A 20-question burst exhausts the free-tier per-minute window after about four answers and every later row comes back canned; those rows are labelled `unmeasured` and are **not** failures.
- `LAST_MODEL` is overwritten by the proofreader's Groq call, so it is not a reliable source label. `LAST_SRC` is.
- Health answers: hard rule in `categoryLine` forbids drug names, doses, "take X" and diagnosis. Do not weaken it. It was added because the bot had been handing out ibuprofen 400mg.
- Episode text answers: `maxOutputTokens 2500` plus `thinkingConfig {thinkingBudget: 0}`. Without those the thinking budget eats the output and answers get cut mid-sentence.

## Money and permissions

No spending, no paid plans, no billing changes (owner said no to Gemini billing). Keys 8-10 are unfilled. Never post outside an approved job; no deletes, edits or reposts; never switch voice or model chain silently; no joke or text posts inside 20:45-21:30 Cairo; no TikTok account.

## Open items for the owner

- Tonight's 21:00 episode: with the allowance gone it cannot render in the approved voice, so under the current rules there is no episode tonight. The alternative is one fallback voice, which needs his approval and a re-approved voice stamp.
- Contest prize still unset (`/prize`); the monthly announcement posts without a prize line and DMs the owner.
- Per-character voices await his approval before any episode changes.

## Gemini keys 8-10: how to add one

- The owner fills them through a vault link, never in chat. Vault items are named `Gemini API key account 8`, `account 9`, `account 10`.
- Copy a filled key to a private file: `tools vault write-file --key password --name "Gemini API key account 8" --return-channel telegram`. It returns a path like `/home/sandbox/.vault/gemini-api-key-account-8-<id>/password`, readable from the workspace box. Never print or echo it.
- Deploy: add `GEMINI8_FILE=<that path>` (then `GEMINI9_FILE`, `GEMINI10_FILE`) to the bot worker deploy command above. `deploy.mjs` maps `GEMINI8` to `GEMINI_API_KEY_8` and so on; the worker's `geminiKeys()` already reads up to `_10`.
- Verify with ONE request against `gemini-3.5-flash-lite` and **no `thinkingConfig`**: that parameter returns 400 INVALID_ARGUMENT on the lite models, so a bare 400 there is the parameter, not the key. Key 8 answered "تمام" in 1.0s and 2.7s on Dec 5.
- Status: key 8 deployed and verified Dec 5 11:44 Cairo. Key 9 link sent to the owner, not yet filled. Key 10 not started.
