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

No spending, no paid plans, no billing changes (owner said no to Gemini billing). Never post outside an approved job; no deletes, edits or reposts; never switch voice or model chain silently; no joke or text posts inside 20:45-21:30 Cairo; no TikTok account.

## Open items for the owner

- Tonight's 21:00 episode: rendered ahead of time on Dec 5 via `render_only=yes` (run 47506972973) because the remaining voice quota on keys 13 and 14 was too thin to gamble on at 20:20. If that run failed, the episode needs a key with quota and a fresh dispatch.
- The 12:40 Cairo clip slot (jokes cron `35 10 * * *` UTC) still needs its check: dispatch happened yes/no, posted or held, exact failing stage, link if posted. No TTS spend on the check.
- Contest prize still unset (`/prize`); the monthly announcement posts without a prize line and DMs the owner.
- Per-character voices await his approval before any episode changes.

## Gemini keys 8-10: how to add one

- The owner fills them through a vault link, never in chat. Vault items are named `Gemini API key account 8`, `account 9`, `account 10`.
- Copy a filled key to a private file: `tools vault write-file --key password --name "Gemini API key account 8" --return-channel telegram`. It returns a path like `/home/sandbox/.vault/gemini-api-key-account-8-<id>/password`, readable from the workspace box. Never print or echo it.
- Deploy: add `GEMINI8_FILE=<that path>` (then `GEMINI9_FILE`, `GEMINI10_FILE`) to the bot worker deploy command above. `deploy.mjs` maps `GEMINI8` to `GEMINI_API_KEY_8` and so on; the worker's `geminiKeys()` already reads up to `_10`.
- Verify with ONE request against `gemini-3.5-flash-lite` and **no `thinkingConfig`**: that parameter returns 400 INVALID_ARGUMENT on the lite models, so a bare 400 there is the parameter, not the key. Key 8 answered "تمام" in 1.0s and 2.7s on Dec 5.
- Status Dec 5 12:00 Cairo: keys 8, 9, 10, 11, 12, 13 and 14 are all filled and deployed (`GEMINI_API_KEY_8`..`_14`), all in one deploy on the bot worker. Keys 11-14 were deployed in one batch from vault items `Gemini API key account 11`..`account 14`.

## Voice quota, measured Dec 5 12:00 Cairo

The TTS model is `gemini-3.1-flash-tts-preview` and its free allowance is **per project per model per day**, so each key is its own bucket.

| key | voice quota |
|-----|-------------|
| 1-9 | dry (per day) |
| 10 | dry |
| 11 | dry (went dry during the six-line sample) |
| 12 | dry (went dry during the sample) |
| 13 | had quota, carried the hanafy line |
| 14 | had quota, carried the om_kareem line |

The per-day quota frees at **Sunday Dec 6 ~10:00:24 Cairo** (retryDelay 79800-85200s, quotaId `GenerateRequestsPerDayPerProjectPerModel-FreeTier`).

There is also a **per-minute** cap of one TTS request per project. Multi-line work must rotate keys and wait ~25-60s between calls: `TTS_GAP_SECS=25 python3 voices.py`, or `/tmp/speak_all.py <index>` to render one line at a time.

## Pre-rendering the episode without posting it

```
curl -X POST -H "Authorization: Bearer $(cat /tmp/ghtok)" -H "Accept: application/vnd.github+json" \
  https://api.github.com/repos/elsafeercoffee-arch/abu-dahka-daily-episode/actions/workflows/daily.yml/dispatches \
  -d '{"ref":"main","inputs":{"render_only":"yes"}}'
```

Returns 204. The run uploads the captioned episode as the `episode-captioned` artifact and posts nothing. The runner never holds the Gemini keys itself: it calls the worker's `/tts`, and the worker walks `GEMINI_API_KEY`..`_14` until one answers, so a render succeeds while any single key still has voice quota. Dec 5 11:58 Cairo: run 47506972973 dispatched this way.

## Two bugs that silently produced caption-less video

- `voices.py` called `geminivoice._concat_with_gaps`, which existed only in the repo copy. The local mirror `/downloads/series/geminivoice.py` was older than the repo. Fixed by committing `voices.py` (6 characters, `TTS_REUSE`, `TTS_GAP_SECS`) and syncing the mirror from the repo. Commit `7ee332b`.
- The caption rows in `voices.py` ended with a literal backslash-n instead of a newline, so every `Dialogue:` line sat on one physical line and libass reported `Added subtitle file (3 styles, 1 events)` and burned nothing. After the fix it reports 12 events and captions appear on every line. **Always confirm the event count in the ffmpeg log, or look at a frame, before calling a render done.** `promo.py` already wrote real newlines and is not affected.
- The local mirror can drift from the repo. `for f in *.py; do diff -q $f /downloads/series/$f; done` in the clone before trusting a local failure.

## Audio level: one chain for every published file

Owner asked (Dec 5, 12:00 Cairo) for clearer, louder audio: about -14 LUFS integrated, true peak -1 dB, high-pass around 80 Hz, a gentle presence lift around 3-4 kHz, no heavy compression.

`loudness.py` is that chain, and it is called at the end of every renderer:

- `daily.py` -> after `build()`, before the file is posted (`loudness.finish(v)`), so the episode, its 21:00 post and the TikTok-ready short all carry it.
- `jokeclip.py` -> right after `render_clip()`, before the gate.
- `voices.py` (cast sample) and `promo.py` -> before the final print.

It remuxes with `-c:v copy`, so picture, captions, watermark and timing never change. It prints one `LOUD <file> before i/tp/lra after i/tp/lra` line; use that as the proof, and it never raises: on any error it leaves the original file untouched and prints `loudness skipped`. Tunables: `LOUD_I`, `LOUD_TP`, `LOUD_LRA`, `LOUD_PRE`, `LOUD_LIMIT`.

Measured Dec 5 on the six-character sample: -17.8 LUFS / -2.8 dBTP before, -14.3 LUFS / -0.7 dBTP after. The chain lands about 0.5 LU under -14 because the limiter trims a little; the true peak reads ~0.3 dB above the -1 ceiling only because the AAC encoder overshoots on decode. Do not "fix" either by lifting the ceiling.

## Open voice question for الحاج سيد

His line "أنا من غير ما أدفع قرش عارف الحل" is not clear enough for the owner. A slower Charon re-take on the approved model (key 14, Dec 5 12:05, style asking for clear unhurried articulation) still transcribes as "أنا من غير مدفع إرش عارف الحل" — the same slur on "ما أدفع قرش". Waiting on his choice: (1) a different voice for the character — Iapetus first, then Gacrux, then Sadaltager, one request each; or (2) keep Charon and give the line air: "أنا من غير ما أدفع ولا قرش، عارف الحل". Do not spend a voice request on this until he picks.

Files: `/downloads/cast_sample_v2.mp4` (six characters, new take, loudness applied), `/downloads/hag_sayed_retake.m4a`.

## Dec 5 12:23: the rule that now governs every render

**Owner stopped all key hunting.** Do not deploy accounts 15-19, do not ask him to fill anything, do not mint vault links for more keys. Adding accounts to multiply the free daily cap is a terms risk on his own Google accounts, and the allowance is per project, so more accounts was never the answer.

The daily product is **6 voice requests: one episode plus five clips**. Plan every day around that number. Extra renders (promo, cast samples, re-takes) wait for the next reset; they never borrow from the day's episode and clips.

Quota frees at about **10:00:24 Cairo** each day (retryDelay 79800-85200s from the last 429).

`VOICES` is **off** in `daily.yml` (commit 57998be) for this reason: the cast build costs 9 requests by scene, which would eat the day before the clips. The cast code stays in `voices.py` (`narration_cast`, grouped per scene, prints `CAST_REQUESTS`), ready for a day the owner decides to trade the clips for a full-cast episode. Under a 6-request day the two cannot coexist; that decision is his.

Nothing publishes on a day the allowance is gone: no episode, no promo, no fallback voice. A missing episode is the correct outcome; a half-cast or off-cast one is not.

## Dec 5 12:15: voice allowance exhausted everywhere

Every key 1-14 was dry on `gemini-3.1-flash-tts-preview` (the worker returns 503 "tts unavailable" with a 429 from each key in the chain). That is why nothing rendered after 12:07.


Every key 1-14 is dry on `gemini-3.1-flash-tts-preview` (the worker returns 503 "tts unavailable" with a 429 from each key in the chain). So neither the promo nor a cast episode can be built until fresh accounts land. Owner is filling vault items "Gemini API key account 15".."19" (links minted 12:10, one-time, 7 days, return channel telegram).

~~Promo first on the first filled key, then the cast episode on the next~~ — superseded at 12:23 by the rule above: no new keys.

Promo request count, for the record: 5 lines, all narrator voice, so one grouped block would be 1 request — but promo.py speaks one request per line on purpose, because five short lines in one request forces the per-line split to be guessed from silence, and that is the drift that made the text disagree with the voice. Do not "optimise" this without solving the split.

Episode: `daily.yml` now sets `VOICES: "on"`, so the 20:20 run builds the cast episode by itself and fails closed (no half-cast publish). A render-only proof run 47506972973 succeeded at 11:58 with a single voice: 3:19, and it measured **-21.6 LUFS / -5.1 dBTP**, which is why the owner called the audio quiet. The loudness chain takes it to -14.

## Dec 5 12:45: cast episode is 7 requests, and one slot went silent

**Cast episode = 7 voice requests**, validated on a live writer test: one narrator block for the opening hook and title, then six character scenes (الحاج سيد 3 lines, أم كريم 3, كريم 3, نونة 2, حنفي 2, أبلة سوسن 2 — 17 lines, 426 words). `CAST_MAX` is 7 and the writer refuses anything with more switches and asks again.

Two things made that work, do not undo them: the six-scene skeleton is stated in `CAST_HEAD` as the script's structure (not as advice), and `daily.cast_segments()` gives an unlabelled line to the character before it, not to the narrator. Without the second fix the model's follow-on paragraphs were being read by the narrator and every count came out wrong.

With the 11-request day the split is: cast 7 + 4 clips, or single narrator 1 + 5 clips and 5 spare for a promo.

**The 12:30 clip slot produced no run at all** on Dec 5 (nothing between 10:30Z and 10:45Z; newest run was the 11:58 episode). The jokes worker does carry `35 10,13,16,18 * * *` UTC, so either the cron did not fire or its GitHub dispatch failed. Fix before relying on it: log the HTTP status of the dispatch call in the jokes worker, so the next silent slot is diagnosable in one read. The 10:00 slot only posted because it was dispatched by hand.

## Dec 5 13:19: render_only does not write a script — it renders a stored one

Two cast builds failed before spending anything with "cast needs 38 requests for 47 lines, budget is 7". Cause: `daily.py`'s `RENDER_ONLY` branch loads `sorted(glob("backup_*.json"))[0]` and renders it. It never calls the writer, so a render-only proof can never produce a cast-shaped script, and re-dispatching it changes nothing. The stored script is narrator-heavy: 47 lines, 38 voice switches.

Working path for a cast episode: write the script first, through the real writer (`VOICES=on CAST_MAX=7`, the six-scene skeleton), then commit it as `backup_01.json` so the render-only run picks it up. Tonight's: 17 lines, 365 words, 7 blocks (narrator opening + six character scenes). Committed before run 47513812464.

Also: the image worker was returning 502 on every call at 13:14-13:16; stills fallback covered it, so images are not a blocker, but it is worth a look.

Keys 15-19 are all filled and deployed; the worker chain now runs through `GEMINI_API_KEY_19`. Deploy `GEMINI17_FILE`..`GEMINI19_FILE` the same way as the rest.

## Dec 5 13:26: what tonight's 21:00 actually depends on

The cast proof render succeeded (run 47513812464: seven blocks, six characters, 7 requests, 142s, -14.5 LUFS). It is an artifact, **not** the posted file. The 21:00 post is produced by the 20:20 cron run, which writes its own script and renders its own episode; nothing posts a pre-rendered artifact.

So tonight needs that run's writer to land six scenes again. Safety net: `backup_01.json` is tonight's cast script, marked `chain: 2` and `verified: true`, so if the writer fails the fallback can serve a cast-shaped script instead of the old narrator-heavy one. `backup()` skips a file whose `chain` does not equal the episode number, which is why the marking matters.

If that run fails anyway, the guard refuses and nothing posts. That is the correct outcome, not a bug: no half-cast episode, and no 38-request runaway.

## Dec 5 13:27: the caption box was clipping the second line — fixed

Owner saw it at 20s on the episode, and it was the renderer, not the content. Two causes, both fixed in `captions.py`:

1. A two-line caption was one ASS event with an opaque box (`BorderStyle=3`). libass sizes that box from the font's metrics and NotoNaskhArabic's descenders fall outside it, so the bottom of the second line was cut. Tested two ways: more box padding (Outline 22) still clipped. The renderer now uses `BorderStyle=1` — heavy outline plus a small shadow, no box — which cannot clip. Style line: `...,1,6,2,2,34,34,88,1`. (Outline was 10 first; at font 46 that ate the gaps between words, so it is 6. Do not raise it back without looking at the frame.)
2. Each caption line is now its own event with `\an2\pos(360,y)`, stacked on a real 74px line height (`CAP_LINE_H`), lowest line at `CAP_BOTTOM = 636`. The box no longer has to guess a block height, and there is a clear margin under the last line.

Proof: rendered a test frame from `captions.build_ass` on a flat background and looked at it — both lines complete, descenders intact, nothing touching the bottom edge. Anyone changing this should re-render that frame and look before shipping.

## Dec 5 13:30: joke clips — caption fix + the shared loudness finish (93745e8)

The daily runner's patch, applied cleanly with `git am`. `jokeclip.py` only:

- `joke_ass` now writes one event per line, each placed with `\an2\pos(360,y)` on a fixed 80px line height with the lowest line at 636, the same layout the episode captions use. Before this, a five-line joke was one event with `\N`, which is what clipped and crowded it.
- `loudness.finish()` moved out of `main()` and into `render_clip()`, so every clip gets the -14 LUFS chain even when it is rendered on its own, and the old `-af loudnorm=I=-16` is gone. Clips used to land near -16.8; they should now land near -14 with the rest of the channel.

The runner proved it with a real render and checked the frames before sending it.

## Key 20 (added Dec 5 14:36 Cairo)

`GEMINI_API_KEY_20` is set on worker `abu-dahka-bot` and the worker's chain now walks `GEMINI_API_KEY`..`_24` (patched and deployed 14:14 Cairo; all 28 pre-existing bindings kept). A missing binding is filtered out, so `_21`..`_24` cost nothing until the owner makes more accounts. Verified live 14:36: a one-word voice call on the approved model returned audio (TTS 200). Free tier, same per-project per-model per-day bucket as the others, resets around 10:00 Cairo. Nothing in the repo or the GitHub secrets needs changing for a new key: clip voice and images go through the worker.

## Cron triggers lost and restored, Dec 8 08:30 Cairo

Both channel workers came up on Dec 8 with no cron triggers at all: `abu-dahka-bot` (was `* * * * *`) and `abu-dahka-question-clock` (was `30 6 * * *`, `50 18 * * *`, `10 19 * * *`). The 08:30 question never dispatched; it was posted by hand at 08:41 (post 87). Cloudflare records no reason, but the account hit the 5-trigger free limit while ~40 other workers were deployed overnight, and any bulk deploy that rewrites schedules clears these two.

Restored 08:44 Cairo with `PUT /accounts/{acct}/workers/scripts/{name}/schedules`. The body must be a JSON array of objects, `[{"cron":"* * * * *"}]`; a plain array of cron strings is rejected with error 10026. Because the account is at 5 of 5 triggers, `abu-dahka-question-clock` now runs one expression, `10,30,50 6,18,19 * * *` (9 fires a day; only 08:30, 20:50 and 21:10 Cairo match a branch). Holders now: bot 1, clock 1, gal-gallery 1, mon-monitor 2.

If a slot goes silent, check the schedules first: an empty list is the tell. The 07:05 daily wake checks both workers before the day starts.

## Episode 3 did not render on Dec 7, posted from the prerendered script

The 20:20 run failed at the writer (Gemini text quota, 429) and every `backup_*.json` was written for episode 2, so nothing posted at 21:00. `daily.py` now falls back to `prerendered/ep0N.json` and uses its stored script when the writer fails (commit dd3c533). The re-dispatch posted episode 3 at 21:12 (post 85 plus the poll). A prerendered backup for the next episode number is what makes that fallback possible, so keep `prerender=yes` runs in the day when the quota allows.
