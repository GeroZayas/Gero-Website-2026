# Session Notes: SQLite Errors, Tailwind Toggles, DOP & FastAPI Auth

Everything worked through in the last couple of sessions: a SQLite runtime error, the
`<details>/<summary>` disclosure pattern with Tailwind, why `group` broke a `CREATE TABLE`,
tooling notes, the `SimpleNamespace` → module refactor discussion, per-session log files,
and HTTP authentication/authorization for a single-admin FastAPI site.

> Reference only. No code was changed while writing these notes. The repo owner makes all code changes.

---

## 1. `IndexError: No item with that key` (sqlite3)

When reading rows through the generic `execute_query` helper, the error panel showed:

```
[ERROR] No item with that key
```

### What it is

This is a **Python error, not a SQL error**. With `conn.row_factory = sqlite3.Row`,
rows are accessed by column name: `row["title"]`. If the row has no column with that
name, `sqlite3.Row.__getitem__` raises `IndexError("No item with that key")`.

### Why it happened here

`print_rows_from_db_result()` is hardcoded to the blog schema
(`row["title"]`, `row["lang"]`, `row["created_at"]`, ...), but it is called from the
generic read path. Reading the **`projects`** table — schema `id, name, tags, link,
description` — fails on the first missing column (`row["title"]`).

### Fixes

1. **Schema-agnostic printer** — iterate `row.keys()` instead of hardcoding names.
2. **Only pretty-print blog rows** — pass a `pretty` flag and only call the printer
   when `table == "gero_blog"`.

Lesson: generic helpers must not assume one table's schema.

---

## 2. Collapsible sections: `<details>` / `<summary>`

The blog tag cloud needed a show/hide toggle. Three mental models:

| Approach | State owner | Best when |
|---|---|---|
| `<details>/<summary>` | the browser | pure disclosure, zero JS, free a11y (`aria-expanded`, keyboard) |
| Datastar signal + `data-show` | the server/client state | other parts of the page must react to the state |
| Custom web component | JS class | the widget grows real logic |

### Show a subset of tags first ("show more / show less")

Two fundamentally different places to slice:

- **Slice in Jinja (rendering decision)** — render `all_tags[:5]`, put
  `all_tags[5:]` inside the `<details>`. Hidden tags don't exist in the DOM.
- **Slice with a signal (user state)** — render all pills, then
  `data-show="$expanded || index < 5"`. One signal, no re-render; natural once tag
  clicks also filter the post list.

> Rule of thumb: *slice in the template when the subset is a rendering decision;
> slice with a signal when the subset is user state.*

Avoid the `max-height` + `overflow: hidden` trick: the cutoff is arbitrary pixels and
slices rows of pills in half.

### Nice Tailwind classes for `<details>`

```html
<details class="group">
  <summary class="cursor-pointer select-none list-none
                  [&::-webkit-details-marker]:hidden
                  hover:bg-teal-700            <!-- feedback: transient -->
                  active:scale-95               <!-- press: transient -->
                  open:bg-teal-700 open:shadow-inner  <!-- state: persistent -->
                  transition duration-150">
    All Tags
    <svg class="transition-transform duration-200 group-open:rotate-180">…</svg>
  </summary>
  <div class="flex flex-wrap gap-2 pt-3 mt-2">…pills…</div>
</details>
```

Key points:

- `list-none` + `[&::-webkit-details-marker]:hidden` — removing the default triangle
  needs both (Chrome/Safari quirk).
- `group` on `<details>` + `group-open:*` on descendants — react to open state from
  inside (the rotating chevron).
- `open:*` on the summary itself — persistent state styling vs. transient `hover:`.
- Differentiate *hover* (feedback) from *open* (state) visually; identical colors alone
  don't tell the user whether the panel is expanded.

### A "simple transition" on the content

`<details>` content flips `display: none → rendered`, and **CSS animations restart on
every fresh render** — so a keyframe just works, while a `transition` cannot (nothing
changes value on the same element):

```html
<style>
  @keyframes fade-in-up {
    from { opacity: 0; transform: translateY(-4px); }
    to   { opacity: 1; transform: none; }
  }
</style>
<div class="motion-safe:animate-[fade-in-up_0.2s_ease-out]">…</div>
```

- `motion-safe:` respects the OS "reduce motion" setting.
- Core Tailwind has **no entrance animation** (`animate-spin/ping/pulse/bounce` are
  loops). For ready-made entrance classes, use `tw-animate-css`
  (`animate-in fade-in slide-in-from-top-2 duration-200`), or define
  `--animate-fade-in-up` as a v4 `@theme` token.
- Animate the chevron with a `transition` (real state change); reveal content with an
  `animation` (fresh render). *Transition for "changing", animation for "appearing".*

---

## 3. Reserved keywords in SQLite: `near "group": syntax error`

```
CREATE TABLE resources (
    id INTEGER PRIMARY KEY,
    group TEXT NOT NULL,   -- ← GROUP is reserved (as in GROUP BY)
    ...
```

`GROUP` is a reserved word; SQLite parses `group TEXT` as the start of a grouping
clause → `near "group": syntax error`. Other classic offenders: `order`, `table`,
`select`, `where`, `index`, `values`.

Why the message was unhelpful: SQL is parsed **at run time** per `cursor.execute`, and
parse errors only point "near" the offending token — the *cause* is usually one token
before. The Rich panel caught it correctly; it's just how SQLite reports parse errors.

Fixes:

1. **Rename the column** (`group_name`, `category`) — recommended; a column named
   `group` makes every future query awkward.
2. **Quote it everywhere** (`"group" TEXT NOT NULL`, `"group" = :group`) — works, but
   every mention now owes a quote mark forever.

The DB file never got the table (creation failed), so renaming costs nothing.

---

## 4. SQLite GUI tooling (macOS)

| Tool | Free/OSS | Character |
|---|---|---|
| **TablePlus** | freemium | fastest, native, keyboard-first |
| **DB Browser for SQLite** | free, OSS | shows real schema DDL, exposes triggers/indexes/pragmas |
| **SQLiteStudio** | free, OSS | native (C++/Qt), snappy, best at table-content editing |
| **sqlite-utils** (CLI) | free, OSS | scriptable inserts/upserts, `transform` for schema migrations |
| **sqlite-web** | free, OSS | one-file Flask web UI on any DB |
| DBeaver CE | OSS | Java heavyweight; overkill for a single-file DB |
| Beekeeper Studio | — | no longer fully open source |
| Base | paid | very native Mac schema visualizer |

Practical combo: **SQLiteStudio** for the GUI seat, **sqlite-utils** for scripted
changes (e.g. `sqlite-utils transform db.db resources --rename group group_name`),
and fluency with the `sqlite3` CLI (`.schema`, `.tables`, `.headers on`, `.mode box`)
for quick checks.

---

## 5. HTML-building helpers: performance & paradigm notes

Context: small helper functions (`div`, `anchor`) building HTML strings, grouped in a
`SimpleNamespace`.

### Performance: a non-issue

- Function call overhead: ~0.1 µs/call; page renders dozens → microseconds.
- `SimpleNamespace` attribute lookup: a C-level dict lookup, nanoseconds more than a
  module-global call.
- String `+=` vs f-strings: irrelevant at page scale.

Frame of reference: one Jinja `render_template` does orders of magnitude more work
(template parse/cache, dict lookups, escaping) than all helper calls combined.
Per-call overhead only matters in loops (a 10,000-row table via thousands of calls).

### Paradigm: procedural + data-oriented ✓

- Functions are pure transformations: `str → str`, no state, no side effects.
- `SimpleNamespace` here is only a **namespace** (addresses), not an object with state.
  It becomes OOP-accidental the day it holds mutable attributes.
- More idiomatic Python: **the module itself is the namespace**
  (`from services.html import html as html_procs`). What was adopted: a module
  `services/html/html.py`, imported as `html_procs`.
- DOP (Normand sense) fit: SQLite rows as `sqlite3.Row` (inert data), procedures
  transforming strings, data passed through — no encapsulated state.

### Real bug found: `anchor` double duty

```python
def anchor(innerContent: str, classes: str = ""):
    html = f'<a target="_blank" href="{innerContent}" class="{classes}">'
    html += innerContent   # ← same value as href AND link text
```

- The URL renders as both `href` and the visible text; the parameter name lies.
  Fix: separate `href` and `text` parameters.
- Neither helper escapes content — a `"` or `<` in input breaks the tag (injection
  vector). Correctness, not performance, is the expensive part here.

Follow-ups noted: local variable `html` in `main.py` shadows the module name (avoid
bare `from services.html import html`), `services/html/html.py` is redundantly named
(two identical levels), and the old commented-out definitions should be deleted.

---

## 6. Per-session log files (truncate at startup, append after)

Goal: a text log that starts blank every time the program runs, then grows.

### Two modes

- `"w"` — open and **truncate** (start from zero); creates if missing.
- `"a"` — open and **append** to the end; creates if missing.

The pattern: open **once** with `"w"` at startup, then everything else with `"a"`.

### Pattern A — two small functions

```python
# services/session_log.py
_filename = "session.log"

def start():
    with open(_filename, "w") as f:
        f.write(f"=== session started: {datetime.now()} ===\n")

def write(msg: str):
    with open(_filename, "a") as f:
        f.write(f"{msg}\n")
```

`start()` once at boot; `write()` everywhere else. State lives on disk, not in
memory — each function is a transformation (DOP-friendly).

### Pattern B — stdlib `logging` does it natively

```python
logging.basicConfig(
    filename="session.log",
    filemode="w",        # truncate at startup; default is "a"
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
```

One file descriptor stays open for the whole session (more efficient than re-opening
per write), plus timestamps, levels, and formatting for free. Consistent with the
logging already used in `db.py`.

---

## 7. Authentication & authorization for a single admin

Goal: only Gero, with one chosen password, can reach `/admin`.

### Concepts

- **Authentication** = *who are you?* → `401 Unauthorized` (browser shows the popup).
- **Authorization** = *what are you allowed to do?* → `403 Forbidden`.
- Same user, different meanings: that distinction **is** the two concepts, expressed
  as HTTP status codes.

### Simplest fit: HTTP Basic + a dependency

```python
from fastapi.security import HTTPBasic, HTTPBasicCredentials

security = HTTPBasic(auto_error=False)   # declaration, NOT a gatekeeper

def require_admin(creds: HTTPBasicCredentials | None = Depends(security)):
    if creds is None:                     # exists thanks to auto_error=False
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            headers={"WWW-Authenticate": "Basic"})
    ok_user = secrets.compare_digest(creds.username, ADMIN_USER)
    ok_pass = secrets.compare_digest(creds.password, ADMIN_PASS)
    if not (ok_user and ok_pass):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    return creds.username

@app.get("/admin", dependencies=[Depends(require_admin)])
def admin(): ...
```

Points of confusion resolved:

- `HTTPBasic()` **extracts** credentials from the `Authorization` header into
  `HTTPBasicCredentials(username, password)`. It does not decide anything — the
  dependency is the actual gatekeeper.
- `auto_error=False` hands control to us: missing credentials arrive as `None`
  instead of FastAPI auto-rejecting with a generic 401. Enables logging and
  custom responses.
- `secrets.compare_digest` avoids timing attacks — never compare passwords with `==`.
- HTTP Basic sends base64 (not encrypted!) credentials on **every request** — only
  acceptable under HTTPS.

### Deployment reality check

- **Nothing changes in the Python code** — Basic is standard HTTP; works identically
  behind a domain/reverse proxy.
- **HTTPS becomes mandatory** (credentials cross public networks).
- **Credentials come from the environment** (`os.environ`), not the repo.
- **No logout**: the browser caches Basic credentials per domain and re-sends them
  silently. Closing the browser (or URL tricks) is the only "exit".

### Fixing "no logout": cookie sessions

Basic can't be fixed; the state must move from the browser to the server. Starlette
ships `SessionMiddleware` (signed cookie, no new dependency):

```python
import secrets
from starlette.middleware.sessions import SessionMiddleware

app.add_middleware(SessionMiddleware, secret_key=secrets.token_hex(32))

@app.post("/admin/login")
def login(request: Request, creds: HTTPBasicCredentials = Depends(security)):
    if not secrets.compare_digest(creds.password, os.environ["ADMIN_PASS"]):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    request.session["is_admin"] = True
    return RedirectResponse("/admin", status_code=303)

def require_admin(request: Request):
    if not request.session.get("is_admin"):
        raise HTTPException(status.HTTP_403_FORBIDDEN)

@app.post("/admin/logout")
def logout(request: Request):
    request.session.pop("is_admin", None)   # ← the logout Basic can't have
    return RedirectResponse("/", status_code=303)
```

- The password travels **once** (in the POST); afterwards only the signed cookie.
- Restarting the server with a new `secret_key` invalidates **all** sessions at once —
  a free global logout.
- Bonus with FastAPI: this OAuth2-style wiring lights up the interactive
  auth in `/docs` automatically.

### Decision rule

- One admin, logout not important → HTTP Basic (already in hand).
- Logout button, expiring sessions, password sent once → cookie sessions.
