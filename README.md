# kusamushiri 🌱

*Kusamushiri* (草むしり) is Japanese for "weeding". A desktop app for tidying up your X (Twitter) account.

English | [日本語](README.ja.md)

It bulk-deletes posts and undoes reposts on your own account. It drives a real browser with Playwright and a Qt (PySide6) GUI,
and lets you **review every matching post in a list before anything is deleted**.

![Screenshot](docs/design/gui-populated.png)

> [!WARNING]
> - **Deleted posts cannot be restored.** Review the list carefully. Consider downloading your X data archive first.
> - This is an unofficial tool, not affiliated with X Corp. Browser automation may conflict with X's Terms of Service and can lead to account restrictions. **Use at your own risk.**
> - The app never handles your password. You sign in manually in the browser window it opens, and the session is stored only on your computer.

> [!NOTE]
> The interface is available in Japanese (default) and English. Switch it from the language menu at the bottom of the window and restart the app.
> The GUI labels quoted below are the Japanese ones.

## Features

**Posts, reposts and likes**

- Filter by date range or "older than N days", minimum likes/replies, media presence, replies only, and keywords to include or exclude
- Delete regular posts, undo reposts, and undo likes
- Preview the list and post text, and run only the rows you check
- Save the checked posts to CSV or JSON as a record before deleting them
- Load posts from your X data archive to reach old posts that search misses (optionally oldest first; posts already deleted with this app are skipped)

**Accounts you follow**

- Export your following list to CSV (Excel-ready) or JSON
- Review the accounts you follow (optionally hiding mutual follows) and unfollow only the checked ones
- Fetch each account's last post date, kept per profile and shown in sortable columns

**Safety and multiple accounts**

- Adjustable pacing, prompt cancellation, and automatic waiting on rate limits (HTTP 429)
- Bounded retries for safe failures, and resuming of unprocessed items
- Posts that X reports as already deleted are skipped automatically
- A separate browser profile per account, so you can switch between accounts

## Install

### Prebuilt app (recommended)

Download the archive for your OS from [Releases](https://github.com/kw4r3n/kusamushiri/releases) and extract it.

| OS | File | Run |
|---|---|---|
| Windows | `kusamushiri-windows-x64.zip` | `kusamushiri\kusamushiri.exe` |
| macOS (Apple Silicon) | `kusamushiri-macos-arm64.zip` | `kusamushiri.app` |
| Linux | `kusamushiri-linux-x64.tar.gz` | `kusamushiri/kusamushiri` |

- Chromium (~150 MB) is downloaded automatically the first time you start the browser.
- The builds are unsigned, so your OS may warn on first launch.
  - Windows: SmartScreen → "More info" → "Run anyway"
  - macOS: right-click the app → "Open", or run `xattr -dr com.apple.quarantine kusamushiri.app`

### From source

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.11 for you).

```bash
git clone https://github.com/kw4r3n/kusamushiri.git
cd kusamushiri
uv run kusamushiri
```

Or double-click `start-kusamushiri.bat` (Windows) / `start-kusamushiri.sh` (Linux/macOS).
With pip: `pip install .`, then run `kusamushiri`.

## Usage (GUI)

1. Start the app and enter the target account ID and your filters.
2. Click **ブラウザ起動＆ログイン** (Start browser & log in) and sign in to X manually in the window that opens.
3. Click **ポストを収集＆プレビュー** (Collect & preview) to list the matching posts.
4. Check the rows you want to process (or select all). Read the post text in the preview.
5. Click **選択項目を削除/解除** (Delete/undo selected).

If a batch stops, review the details and resume the remaining items (see [Safety and resuming](#safety-and-resuming)).

### Filter tips

- **含むキーワード** (include) keeps only posts containing any of the keywords.
- **除外キーワード** (exclude) drops posts containing any of them, which is a way to protect posts you want to keep.
- Separate keywords with commas (`,` or `、`). Case and full-width/half-width differences are ignored. Only the text visible on the timeline is checked, not text folded behind "Show more".
- **Post date**: set "from" and "to" separately; with both on, only posts inside the range are targeted. Dates are inclusive and use your computer's time zone.
- **Media**: choose "no images/videos only" to list only posts without media.
- **Target type**: choose reposts only, or posts + reposts. A repost row is undone rather than deleted.
- **Delete/undo interval**: seconds between items. `0` runs them back to back.

### Accounts (profiles)

- **Add profile** creates a separate browser profile. After adding it, click "Start browser & log in" and sign in to that account.
- **Select profile** switches between them. Login state and settings (filters, etc.) are stored per profile.
- While the browser is stopped you can rename or delete a profile. Deleting removes only this app's saved login and settings for it; your X account and posts are untouched. `default` cannot be renamed or deleted.
- After login, the app warns if the logged-in account differs from the one in the input field, and fills the field in if it was empty.
- Profiles and settings live in your user data directory (e.g. `%LOCALAPPDATA%\kusamushiri` on Windows, `~/.local/share/kusamushiri` on Linux). Logs go to the user log directory.

### Use a CLI TOML recipe in the GUI

Stop the browser and any running job, then use **TOML設定を読み込む** (Load TOML settings) at the top right to select a `kusamushiri*.toml` file.
The GUI switches to its profile and applies the collection filters, action intervals, retry settings and traffic modes.
Loading never collects, deletes or rewrites the TOML. Review the settings, log in, collect, and run only the posts you check.

- The GUI shows the browser and confirms deletion even with `headless = true` or `confirm = false`.
- Without `[delete]`, **Enable delete / undo** is off. Turn it on yourself if you want to delete.
- `older_than_days` loads as a relative "older than N days" filter and is resolved on the day of collection, so there is no need to reload the recipe on another day.
- With `archive`, Collect reads that file. Clear **Archive path** to collect from X instead.
- Relative `archive` / `output_dir` paths resolve beside the TOML. The output directory is only the initial location for **Save checked**; lists are not saved automatically.
- Traffic policy and ancillary rate-limit mode apply before browser startup. Stop the browser before changing them.
- Values outside the GUI's ranges or precision (for example integers outside the 32-bit range, more than 12 decimal places, or a keyword containing a comma) cause a load error instead of being silently changed. A failed load keeps the current settings and list.

## Command line (CLI)

The download also contains `kusamushiri-cli`. Nothing else needs installing.

| Environment | Executable |
|---|---|
| Windows | `kusamushiri-cli.exe` |
| macOS | `kusamushiri.app/Contents/MacOS/kusamushiri-cli` |
| From source | `uv run kusamushiri-cli` |

### The easy way: answer questions once, then repeat

Start `kusamushiri-cli` without arguments (on Windows, double-click `kusamushiri-cli.exe`).
It asks for the profile, filters (for example "older than 30 days", keywords to keep) and whether to delete,
saves your answers to `kusamushiri.toml`, and then runs:

1. Signs in if needed (a browser window opens the first time).
2. Collects the matching posts and saves the list to `kusamushiri-lists/posts-<date>.csv`.
3. Shows a preview and asks before deleting. Delete rows from the CSV before answering to remove them from the run; only the rows left in the file are processed.

Next time, starting it again offers to reuse your saved settings, or run `kusamushiri-cli run kusamushiri.toml`.
To keep several setups (for example one for old posts and one for likes), choose "新しい設定を作る" (Create new settings) and give it a name such as `likes`.
It is saved as `kusamushiri-likes.toml`; each start lists every `kusamushiri*.toml` in the current folder to pick from,
and `kusamushiri-cli run kusamushiri-likes.toml` runs one directly.

The file is plain text with comments, so you can edit it to change filters.

- Without a `[delete]` table, a run only writes the list.
- `confirm = false` under `[delete]` skips the question (for scheduled runs).
- When reading an archive, `order = "oldest"` or `"newest"` under `[collect]` picks which posts come first.

A minimal deletion setup:

```toml
[delete]
interval = 3.0
confirm = true
```

Rebuilding a recipe in the question wizard overwrites the file and its comments. To keep them and only add missing settings, use `update-recipe` (see [Advanced settings](#advanced-settings)).

### Individual commands

```bash
kusamushiri-cli login --profile main                 # sign in once in the opened window
kusamushiri-cli collect --profile main --headless --older-than 30 --exclude keep -o posts.json
kusamushiri-cli archive twitter-archive.zip --profile main --order oldest -o old.json
kusamushiri-cli delete posts.json --profile main --headless --dry-run   # list only
kusamushiri-cli delete posts.json --profile main --headless --interval 3 --failed-output failed.json
kusamushiri-cli following --profile main --skip-mutual -o follows.csv
kusamushiri-cli last-posts follows.csv --profile main -o follows.csv
kusamushiri-cli unfollow follows.csv --profile main --headless
```

- Lists are the same CSV / JSON files the app exports, and profiles are shared with the app.
- `login` always opens a window. Other commands accept `--headless` and stop if the profile is not signed in.
- On Linux with Xvfb installed, `--headless` runs a normal Chromium on an invisible virtual X11 display. Otherwise it uses Chromium's new headless mode with the installed browser's user agent. Both avoid the default `HeadlessChrome` name, because X refused some page requests when the browser named itself that. If a headless run still fails, try it without `--headless`.
- `delete` and `unfollow` ask for confirmation; pass `--yes` for unattended runs.
- `--dry-run` only lists the input rows: no browser, no receipts written.
- Ctrl+C stops after the current item; a second Ctrl+C aborts.
- Messages are in Japanese; add `--lang en` for English.
- Exit codes: `0` success, `1` some items failed, `2` invalid input, `130` interrupted or stopped by a rate limit.
- Run `kusamushiri-cli COMMAND --help` for every option.

## Safety and resuming

Deletion and undo follow these rules.

**Pacing and rate limits**

- Defaults: a 3-second interval between items and a 120-second quiet pause after every 25 newly confirmed successes. These are conservative starting points, not thresholds X has said are safe.
- On HTTP 420/429 the app waits until the `Retry-After` deadline (or `x-rate-limit-reset` when there is none). During a long wait the browser is put offline so no new requests reach X.
- The deadline is saved, so restarting early does not reconnect before it expires.
- For limits without a server deadline, it pauses up to 3 times (120, 240, 480 seconds) and then stops. It also stops if a single required wait exceeds the cap (1800 seconds by default).
- After a limit, the item interval is at least 5 seconds.

**Posts that are already deleted**

When X itself says a post is gone, it is skipped instead of counted as a failure: an HTTP 404/410, or a "deleted" answer to `TweetDetail` / `TweetResultByRestId` for that exact post ID. Deleted `post` rows are also recorded in `deleted-posts.json`. Protected, suspended, rate-limited or unreadable answers are never treated as deleted.

**When a run stops**

- A stop where nothing was sent (a rate limit before the click, or a `blocked` / `auth` stop before sending) is recorded as `pending`, and the next run simply resumes it.
- Outcomes that may have been sent (`inflight`, `ambiguous`, and a `blocked` / `auth` / `permanent` result after the delete request was sent) are **held** to avoid repeating them. Check the post on X, then record the result with `kusamushiri-cli resolve`.
- Authentication or permission errors, permanent failures and uncertain outcomes are never retried automatically.
- Only failures proven safe are retried, at most 3 times per item.
- `--failed-output` saves both failed and unprocessed rows.

Inspect the state offline with `kusamushiri-cli progress --profile NAME` (no browser). Use `recover` for a lock left by a crash. Never edit or delete `action-progress.json` by hand: that would erase cooldown deadlines and other receipts. See [stop and resume](docs/stop-resume.md) for the full procedure.

## Advanced settings

<details>
<summary>Wait, retry and traffic settings</summary>

For normal use, `interval` and `confirm` under `[delete]` are enough. Everything else is optional tuning with sensible defaults.

- In the GUI, use **運用設定** (Operations settings) → wait/retry settings. Values are saved per profile and are not synced with any TOML file.
- In the CLI, use options on `delete` / `run`; in a recipe, use `[delete]`.
- Precedence is **explicit CLI option > TOML `[delete]` value > default**. CLI overrides never rewrite the TOML.
- `delete LIST --recipe FILE` reads only pacing/retry values. It does not inherit the recipe's collect filters, profile, headless or confirmation settings.
- Saved cooldown deadlines are runtime state, not settings. Changing flags or TOML never erases them or reconnects before a server's `Retry-After`.

| TOML `[delete]` key | CLI option | Unit | Default |
|---|---|---|---:|
| `interval` | `--interval` | seconds between items | 3 |
| `confirm` | recipe workflow only; direct `delete` uses `--yes` | boolean | true |
| `batch_size` | `--batch-size` | pause after this many new confirmed successes (0 disables) | 25 |
| `batch_pause` | `--batch-pause` | seconds | 120 |
| `max_retries` | `--max-retries` | additional safe retries per item | 3 |
| `retry_delay` | `--retry-delay` | seconds (doubles each retry) | 60 |
| `retry_max_delay` | `--retry-max-delay` | seconds (cap on the doubling backoff) | 900 |
| `retry_max_wait` | `--retry-max-wait` | maximum seconds for one required wait | 1800 |
| `wait_limit_mode` | `--wait-limit-mode` | per-wait / total (legacy cumulative mode) | per-wait |
| `max_cooldowns` | `--max-cooldowns` | cooldowns allowed without a server deadline | 3 |
| `cooldown_delay` | `--cooldown-delay` | seconds (doubles each time) | 120 |
| `rate_limit_interval` | `--rate-limit-interval` | minimum item spacing after a limit, in seconds | 5 |
| `interval_jitter` | `--interval-jitter` | random 0..N seconds added to the interval (0 disables) | 0 |
| `ancillary_rate_limit_mode` | `--ancillary-rate-limit-mode` | global / isolate-known | global |
| `traffic_policy` | `--traffic-policy` | off / report / enforce | off |

Example: an 8-second interval, everything else at its default.

```toml
[delete]
interval = 8.0
confirm = true
batch_size = 25
batch_pause = 120.0
max_retries = 3
retry_max_wait = 1800.0
ancillary_rate_limit_mode = "global"   # use "isolate-known" to opt in
```

[examples/delete-tuning.toml](examples/delete-tuning.toml) is a commented starting point. Copy its keys into your existing single `[delete]` table rather than duplicating the table. Valid ranges:

- Retry and cooldown counts: integers 0–20
- `batch_size`: integer 0–10000
- Waits and seconds: finite numbers ≥ 0. Zero disables only the corresponding local delay.
- `retry_max_wait = 0` stops with the deadline saved as soon as any wait is required.
- A nonzero `retry_max_delay` must be at least both initial delays (`retry_delay`, `cooldown_delay`).

Raising counts alone does not show that a limit has cleared. If limits recur, lengthen the item interval or the quiet pause.

**Wait mode (`wait_limit_mode`)**

With the default `per-wait`, `retry_max_wait` caps each single wait and waits are not added together. Use `wait_limit_mode = "total"` (or `--wait-limit-mode total`) for the old cumulative behavior. The GUI always uses `per-wait`. See [wait settings](docs/wait-settings.md) for what zero means for each value.

**Ancillary traffic isolation (`ancillary_rate_limit_mode`)**

By default (`global`), any HTTP 420/429 triggers a global pause. The opt-in `isolate-known` treats limits on a few unrelated background endpoints (`ViewerBadgeCounts`, `CreatorStudioTabBarItemQuery`, `fleetline?only_spaces=true`, `account/settings.json`) separately: it blocks only those requests locally and keeps deleting.

- Limits on deletion, target loading or unrecognized requests still trigger the global pause.
- It does not establish independent server quotas or guarantee that deletion is allowed.
- This mode's stop/storage behavior has not had an independent re-review. Preview with `--dry-run` and try it on a few posts first.

**Traffic allowlist (`traffic_policy`, experimental)**

Judges requests by name during delete/undo batches only. Startup, sign-in checks, home loads and collection are never covered.

- `off` (default): changes nothing.
- `report`: blocks nothing and records an allow/block decision for every request in the diagnostics.
- `enforce`: aborts unlisted requests in the browser. It admits only the target post page, scripts/styles/fonts from `x.com` and `*.twimg.com`, `TweetDetail` / `TweetResultByRestId` GETs, the `Viewer` GET used to restore the signed-in identity, and one delete/undo POST at the confirmation click.

Under `enforce`, a transient failure before the request is sent (for example a page-load timeout) is retried normally up to `max_retries`. A non-retryable failure before sending (such as a missing menu) stops the batch, but because nothing was sent the item stays pending and the next run resumes it. Blocking requests makes the session look different from a normal browser, and how X treats that is unknown. Record with `report` first, then try `enforce` on a few posts.

**Add missing defaults to an existing recipe**

Updating the app or loading a recipe never rewrites your TOML; omitted settings simply use the current defaults. To write those defaults into the file, use `update-recipe`:

```bash
kusamushiri-cli update-recipe kusamushiri-cleanup.toml --dry-run   # show the diff only
kusamushiri-cli update-recipe kusamushiri-cleanup.toml             # update (creates a backup)
kusamushiri-cli update-recipe --all --dry-run                       # preview every kusamushiri*.toml here
```

- Existing values, comments and ordering are kept; only missing settings with concrete defaults are added (an absent `[delete]` stays absent).
- The update first creates a `FILE.bak-<UTC timestamp>` backup and replaces the file atomically after validation. Repeating it changes nothing and adds no backups.
- Invalid TOML or invalid values abort without writing anything. It never starts a browser, collects or deletes.
- With no file argument it uses `kusamushiri.toml`. `--all` covers only `kusamushiri*.toml` directly in the current folder (backup/temporary copies are excluded).

See also [stop and resume](docs/stop-resume.md), [wait settings](docs/wait-settings.md) and [the traffic allowlist design notes](docs/minimum-traffic-prototype.md).

</details>

<details>
<summary>Sharing sanitized diagnostics for bug reports</summary>

Diagnostic logging is on automatically. It records local trace/item/request IDs, endpoint names and methods, timings, HTTP status, `Retry-After`, and whether a request was sent and how it ended. It never records credentials, full URLs or query strings, post IDs, post text, response bodies or error messages.

When reporting a problem, share an export rather than the full app log. The command reads logs only and starts no browser:

```bash
kusamushiri-cli diagnostics > kusamushiri-diagnostic.jsonl                 # latest trace
kusamushiri-cli diagnostics --summary > kusamushiri-diagnostic-summary.json # aggregate summary
```

- Options: `--trace <12-character ID>`, `--max-events 1000`, and `--log PATH` to read another log (its three rotations are included).
- To investigate the first 429, you can press Ctrl+C once that event appears; there is no need to sit through a long cooldown.
- Logging adds no requests or waits and changes no rate-limit policy.

The endpoint names that can appear are described in [public endpoint diagnostics](docs/public-endpoint-diagnostics.md).

</details>

## Limitations

- Changes to X's web UI can break the tool. Please open an issue if it stops working.
- Deleting many posts quickly may trigger rate limits or account restrictions; keep a reasonable interval.
- Do not interact with the automated browser window while it is running.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). GUI design notes and screenshots are in [GUI design](docs/design/gui-design.md).

## License

[MIT](LICENSE)
