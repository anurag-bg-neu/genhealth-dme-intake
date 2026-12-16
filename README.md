# DME Order Intake

A small Python service for durable medical equipment (DME) orders. You sign up, log in, and upload a faxed or scanned order PDF. The service reads five fields from it: the patient's first name, last name and date of birth, plus the ordering provider's name and NPI. It checks each value and saves an order that only you can see.

When a value is missing or fails a check, the service leaves that field empty and records why, then marks the order `needs_review` so a person can look at it. It never guesses a value. You can also create, list, edit and delete orders yourself.

Built with FastAPI, SQLModel and SQLite, and managed with [uv](https://docs.astral.sh/uv/). Google's Gemini reads the PDF.

## Setup

You need a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). Everything except the upload works without one.

1. Install uv (it installs Python for you if needed):

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   On Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

2. Get the code and install the dependencies:

   ```bash
   git clone https://github.com/anurag-bg-neu/genhealth-dme-intake.git genhealth-dme-intake
   cd genhealth-dme-intake
   uv sync
   ```

3. Create your settings file and add your key:

   ```bash
   cp .env.example .env
   ```

   Open `.env` and fill in `GEMINI_API_KEY=your-key`. You can leave the other lines as they are:

   | Variable | If left empty |
   |---|---|
   | `GEMINI_API_KEY` | The app still starts, but uploads return `503` |
   | `GEMINI_MODEL` | Uses `gemini-3.1-flash-lite` (the template already sets it) |
   | `JWT_SECRET` | The app makes up a random one each time it starts, so you have to log in again after a restart |

4. Start the server:

   ```bash
   uv run uvicorn app.main:app
   ```

   It listens on http://127.0.0.1:8000. Check it with `curl http://127.0.0.1:8000/health`, which should print `{"status":"ok"}`. Orders are saved to `orders.db` in the project folder.

## Try it

Open a second terminal in the project folder and paste these commands one at a time.

```bash
# 1. Sign up (the password needs at least 8 characters)
curl -s -X POST http://127.0.0.1:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"a-long-password"}'

# 2. Log in and keep the token in a shell variable
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/auth/token \
  -d 'username=me@example.com&password=a-long-password' \
  | uv run python -c 'import sys, json; print(json.load(sys.stdin)["access_token"])')

# 3. Upload the sample order (this takes a few seconds)
curl -s -X POST http://127.0.0.1:8000/orders/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F file=@samples/sample_dme_order.pdf | uv run python -m json.tool

# 4. List your orders
curl -s http://127.0.0.1:8000/orders \
  -H "Authorization: Bearer $TOKEN" | uv run python -m json.tool
```

If you'd rather not use curl, open http://127.0.0.1:8000/docs in a browser:

1. Run `POST /auth/register` with "Try it out".
2. Click **Authorize**, enter your email as `username` along with your password, and log in.
3. Run `POST /orders/upload` and choose `samples/sample_dme_order.pdf`.
4. Run `GET /orders`.

### What the sample returns

`samples/sample_dme_order.pdf` is a faxed order: three pages of fax plus a blank fourth page. Uploading it saves this order (the timestamps will differ):

```json
{
  "patient_first_name": "Marie",
  "patient_last_name": "Curie",
  "patient_dob": null,
  "provider_name": "Arjun Raj",
  "provider_npi": null,
  "id": 1,
  "status": "needs_review",
  "issues": [
    {"field": "patient_dob", "code": "implausible_date",
     "raw_value": "12/05/1900", "evidence": "12/05/1900", "page": 1},
    {"field": "provider_npi", "code": "invalid_npi_checksum",
     "raw_value": "9182734556", "evidence": "Prescriber NPI: 9182734556", "page": 1}
  ]
}
```

- **Marie Curie** and **Arjun Raj** are saved. The service removes the "D.P.M" credential from the provider's name.
- **Date of birth is left empty and flagged.** 12/05/1900 would make the patient over 120 years old.
- **NPI is left empty and flagged.** 9182734556 fails the NPI check digit.
- The order is marked **`needs_review`**. Each issue keeps what the document said, the line it came from and the page number, so a reviewer can find it.
- The referring physician on page 2 (Gregory House) is not picked as the provider.

The rules behind these results have automated tests: `9182734556` is a test case for a bad check digit, and dates more than 120 years ago are rejected. What Gemini reads from this particular PDF can only be checked by running it for real, and I checked this result by hand. Gemini's output can vary from run to run.

To fix an order, send the corrected value with `PATCH`. The service checks the value, clears the issue for that field and works out the status again:

```bash
curl -s -X PATCH http://127.0.0.1:8000/orders/1 \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"provider_npi":"1234567893"}'
```

## Endpoints

Every `/orders` endpoint needs `Authorization: Bearer <token>`.

| Method | Path | What it does | Success |
|---|---|---|---|
| `GET` | `/health` | Checks the database connection | `200` |
| `POST` | `/auth/register` | Signs up with `{email, password}`. The password needs 8 to 128 characters | `201` |
| `POST` | `/auth/token` | Logs in with form fields `username` (your email) and `password`, and returns `{access_token, token_type}` | `200` |
| `POST` | `/orders/upload` | Takes a PDF as the multipart field `file`, reads the fields and saves an order | `201` |
| `POST` | `/orders` | Creates an order from JSON. Any field can be left out | `201` |
| `GET` | `/orders` | Lists your orders, newest first, with `?limit=`, `?offset=` and `?status=complete` or `?status=needs_review`. Any other status is a `422` | `200` |
| `GET` | `/orders/{id}` | Gets one of your orders | `200` |
| `PATCH` | `/orders/{id}` | Checks the fields you send, saves them, clears the issues for those fields and works out the status again. Issues on fields you didn't send stay | `200` |
| `DELETE` | `/orders/{id}` | Deletes an order | `204` |

An order has the five fields, plus `id`, `status`, `issues`, `created_at` and `updated_at`. The server sets `status` and `issues`. If a client sends them, they are ignored.

## How it avoids guessing

Gemini only reads the document. Python code decides whether each value is valid.

1. **Gemini reads.** For each field, Gemini returns the text exactly as written, the line it came from and the page number. The instructions tell it to pick the ordering provider, never the referring one, to copy text without fixing it, and to return nothing when a value is missing, unclear or conflicting.
2. **Python checks.** The checks always give the same answer for the same input:
   - **Names** may contain letters, spaces, apostrophes, hyphens and periods, so `O'Brien`, `Smith-Jones` and `José` all pass. Digits and other symbols fail. Credentials such as MD, DPM, NP and PA-C are removed from the provider's name. Some credentials are also surnames (DO, CO, PA, PT, OD, DC, MS, OT). At the end of a name without a comma, such a token is removed only when it is dotted (`D.O.`) or in capitals after a mixed-case name (`John Smith DO`). Written as a name (`Minh Anh Do`) it is kept. In an all-capitals name (`MINH ANH DO`) it can't be told apart, so the field is left empty with an `ambiguous` issue.
   - **A patient name written as `LAST, FIRST`**, such as `DOE, JANE M`, in either name field fills both: last name `DOE`, first name `JANE`. A trailing middle initial is dropped, and the case is kept as written. If the other name field disagrees (ignoring case), that field is left empty with an `ambiguous` issue instead of picking one. A name with more than one comma, or nothing on one side of it, fails as `invalid_format`. So does a name where only a suffix follows the comma (`Smith, Jr.`, `King, III`): the suffix is never taken as a first name.
   - **Date of birth** must be a real date written month first, such as `04/02/1950`, `1950-04-02` or `April 2, 1950`. Day-first dates like `25/12/1950` and two-digit years like `04/02/50` are rejected rather than guessed. Dates in the future or more than 120 years ago are rejected too. A date with no separators must have exactly 8 digits (`19500402`), since `1950112` could be November 2 or January 12. Stray spaces around the separators, as in `03 / 14 / 1961`, are removed. A date with letters where digits belong, such as `O3/14/1961` (letter O) or `03/l4/1961` (letter l), is flagged as `ocr_suspect`: the letters are never swapped for digits.
   - **NPI** must be 10 digits (0-9 only, not digits from other scripts) with a valid check digit. Spaces and dashes are removed, and nothing else is changed.
3. **A value that fails is never fixed.** The field is saved empty, and the order gets an issue `{field, code, raw_value, evidence, page}` that keeps the original text. Long text in an issue is cut to 500 characters, and a page number outside the document is dropped.
4. **Status is worked out, never set.** An order is `complete` only when all five fields have values and there are no issues. Otherwise it is `needs_review`.

Uploads and manual entry behave differently on purpose. An upload with bad values still saves the order, with issues, so nothing is lost. A `POST` or `PATCH` with a bad value is rejected with `422` and nothing changes. Sending an empty value is allowed: the field stays empty and the order needs review.

### Issue codes

| Code | Meaning |
|---|---|
| `missing` | No value |
| `invalid_format` | Not a usable name, date or 10-digit NPI |
| `invalid_npi_checksum` | 10 digits, but the check digit is wrong |
| `implausible_date` | Date of birth is in the future or more than 120 years ago |
| `ocr_suspect` | Date of birth has letters where digits belong, such as `O3/14/1961`, likely a scanning error. Not corrected |
| `ambiguous` | A `LAST, FIRST` patient name disagrees with the other name field, or an all-capitals provider name ends in a token that could be a credential or a surname, such as `MINH ANH DO` |

Other conflicting values aren't flagged as `ambiguous`. When a document gives conflicting values, Gemini is told to return nothing, so the field shows up as `missing`.

## Errors

Every error has the same shape, `{"code": "...", "detail": "..."}`. Errors never repeat the values you sent.

| Status | `code` | When |
|---|---|---|
| `400` | `bad_request` | An upload's `Content-Length` header is not a number |
| `401` | `unauthorized` | No token, a bad or expired token, or a wrong email or password |
| `404` | `not_found` | The order doesn't exist or belongs to someone else. Another user's order returns 404, never 403, so you can't tell whether it exists |
| `409` | `conflict` | The email is already registered (case doesn't matter). Two sign-ups at once with the same email also give one `409`, not a server error |
| `411` | `length_required` | An upload was sent without `Content-Length` (chunked) |
| `413` | `content_too_large` | The file is over 14 MB. An upload body over 14 MB plus 64 KB is refused from its `Content-Length`, before the body is read and before the token is checked |
| `415` | `unsupported_media_type` | The file is not a PDF. The service checks the file's contents, not its name or declared type |
| `422` | `validation_error` | The request body or a query value (such as `?status=`) is invalid, the file is missing, or a `POST`/`PATCH` value fails a check. `detail` lists every failing field, with its issue code |
| `422` | `unprocessable_content` | The PDF is empty, encrypted, unreadable, has no pages or has more than 50 pages |
| `502` | `bad_gateway` | Gemini returned a reply that doesn't match the expected format, or rejected the request |
| `503` | `service_unavailable` | `GEMINI_API_KEY` is not set, or Gemini is unavailable or rate-limited after a retry |
| `504` | `gateway_timeout` | Gemini didn't answer within 60 seconds |
| `500` | `internal_server_error` | An unexpected server error, such as a database failure. Nothing is saved, and the log records only the error type. Database errors never include the values sent |

Once a key is set, the file is checked before Gemini is called. The `Content-Length` checks (`400`, `411`, the early `413`) come first in every case. Without a key, every other upload returns `503` before any file check, so the `413`, `415` and `422` file errors only appear with a key. When Gemini fails, nothing is saved. A rate limit or server error from Gemini gets one retry, two attempts in all.

## Tests

The tests need no API key and no network:

```bash
uv run pytest       # 240 tests
uv run ruff check   # lint
```

The tests never read `.env`, block every network connection, use a fresh in-memory database for each test, and replace Gemini with a fake. They cover:

- sign-up and log-in
- order create, read, list (with the status filter), edit and delete
- per-user access
- every check above
- the upload flow
- every error code in the table
- the retry and timeout rules
- that logs contain no patient data, including when the database fails
- token edge cases: expired, no expiry, unsigned, and a user that no longer exists

The one thing they don't cover is what the real Gemini reads from a real PDF. I checked that by hand with the sample above.

## Key decisions

- **Gemini reads the document directly**, including scans, faxes and multi-page files, with no separate text-recognition step. The catch is that patient data is sent to Google. Real use would need a signed data-protection agreement with Google that covers health records.
- **The model reads and the code checks.** Nothing the model returns is trusted until fixed rules in our own code have checked it.
- **An empty field beats a guess.** A bad value is saved as empty, and the original text is kept next to it for a reviewer.
- **Each user sees only their own orders.** Every database lookup filters by the logged-in user. Another user's order looks the same as one that doesn't exist.
- **Logs hold no patient details.** They record order numbers, status and issue codes only, never names, dates of birth, provider numbers or document text. A test checks this.
- **The uploaded file is not kept.** Only the extracted values are saved, which means less patient data stored.
- **A missing Gemini key doesn't stop the app.** Sign-up, log-in and manual orders still work, and only uploads report that reading documents isn't set up.
- **Simple storage.** A single database file on disk, with tables created when the app starts. Nothing else to install or run.

More detail is in [docs/decisions.md](docs/decisions.md).

## Known limits

- **Patient data goes to Google.** Don't upload real patient records without a signed agreement with Google that covers health data.
- **Gemini can misread a document.** The checks catch values that are impossible or badly formed, but not a wrong name that still looks like a name, or a wrong date that is still plausible. Someone should still look over results before they're used.
- **Dates are read month first only.** A document that writes the day first is flagged for review instead of being read.
- **Most conflicting values aren't flagged as conflicts.** They come back as missing. Only a `LAST, FIRST` name that disagrees with the other name field is `ambiguous`.
- **Names without a comma are never reordered.** `JANE DOE` written in one field is not split, since the order can't be told apart reliably.
- **Scanning errors are flagged, not fixed.** `ocr_suspect` covers only dates of birth; letters in an NPI are reported as `invalid_format`.
- **The provider number is checked for its form, not looked up.** A well-formed number that belongs to no one, or to a different provider, passes.
- **Size limits.** Files can be up to 14 MB and 50 pages, and a single read must finish within 60 seconds.
- **Not built for heavy use.** The single database file doesn't handle many writes at once. There's no way to upgrade the database layout without starting over, and no rate limiting or password reset.
- **Log-ins reset on restart if `JWT_SECRET` is empty.** Set it in `.env` to keep people logged in across restarts. With more than one server worker, each worker makes its own secret and tokens fail at random, so set it. A short `JWT_SECRET` is accepted without a warning.
- **Uploads hold a worker while Gemini reads.** A read can take up to about two minutes with the retry, and a few slow reads at once can use up the server's worker threads.
- **The upload size limit trusts `Content-Length`.** It relies on the server (uvicorn) not reading more than the header declares. Behind another server, set a body size limit there too.
- **Log-in timing shows which emails are registered**, since a password is only checked for a known email. Sign-up's `409` shows this anyway.
- **Clearing a field with `PATCH` removes its issue.** Setting a field to `null` drops that field's old issue, and no `missing` issue is added. The order is still `needs_review`, but `issues` doesn't say why.
- **A `LAST, FIRST` value in `PATCH` replaces both name fields**, without checking the name already stored.
- **Placeholder text passes as a name.** If Gemini returns `Unknown` instead of nothing, it is saved as a name. The instructions tell Gemini to return nothing.
- **A suffix inside the first name is kept there.** `Smith, John Jr.` gives first name `John Jr.`.
- **Validation messages for an email can quote part of it**, such as which character is not allowed. These messages never contain patient data.

## How I used AI to build this

I built this with Claude Code, one session per phase, and committed after each phase. The sessions are exported in [docs/agent-sessions](docs/agent-sessions):

| Session | What happened |
|---|---|
| [01-plan.txt](docs/agent-sessions/01-plan.txt) | Turned the brief into [requirements](docs/requirements.md), a timed [plan](docs/plan.md) and [decisions](docs/decisions.md), before writing any code |
| [02-skeleton.txt](docs/agent-sessions/02-skeleton.txt) | Scaffold: settings, sign-up and log-in, per-user order endpoints, health check, tests, and [CLAUDE.md](CLAUDE.md) with the agent's rules |
| [03-validators.txt](docs/agent-sessions/03-validators.txt) | Asked how NPI check digits and date formats work, then had the agent write failing tests first, then the checks |
| [03b-manual-testing-app.txt](docs/agent-sessions/03b-manual-testing-app.txt) | Commands for testing the app by hand |
| [05b-readme-check.txt](docs/agent-sessions/05b-readme-check.txt) | This README: written from the code and tests, then tested end to end by a subagent following it as a new user, with the real sample upload |
| [04-extraction.txt](docs/agent-sessions/04-extraction.txt) | The upload endpoint: Gemini reading, retries and timeouts, error mapping, and tests with a fake Gemini |

Some sessions contain the full history of earlier ones, because they were exported from the same conversation.

What kept the agent on track:

- **Plan first.** The agent wrote the requirements, plan and decisions before any code, and every later prompt pointed back to them.
- **Rules in [CLAUDE.md](CLAUDE.md).** Never read `.env`. Never edit a test to make it pass. No patient data in logs. Tests stay offline and independent of each other. The agent is also blocked from reading `.env` in [.claude/settings.json](.claude/settings.json).
- **Specific prompts.** Each prompt named the exact behavior wanted, for example "9182734556 must fail", "another user's order = 404" and "missing key: 503 at request, not at startup".
- **Checks before every commit.** `uv run ruff check` and `uv run pytest` must both pass. I ran the real sample upload by hand.
