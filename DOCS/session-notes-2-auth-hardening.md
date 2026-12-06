# Session Notes 2: Auth Hardening, Dependency Gotchas & Cookie Flags

Follow-up to the auth section in `session-notes-sqlite-details-dop-auth.md`:
implementing the single-admin login flow, the FastAPI dependency gotcha that broke it,
and the security review checklist that came out of auditing the result.

> Reference only. No code was changed while writing these notes. The repo owner makes all code changes.

---

## 1. Forms in FastAPI: getting user input

Two paths for getting user input into an endpoint:

### Classic: HTML form → POST → `Form()`

```html
<form action="/login" method="post">
    <input type="password" name="password">
    <button>Entrar</button>
</form>
```

```python
from fastapi import Form

@app.post("/login")
def login(request: Request, password: str = Form()):
    ...
```

The input's `name` attribute is the key the browser packs into the POST body;
the FastAPI parameter name must match it.

### Datastar: signals without reload

`data-bind` keeps a signal in sync per keystroke; `@post(...)` sends the signals.
Best for interactive pieces (search, filters). **Use the classic form for login** —
full navigation is the safest pattern for authentication, and the redirect clears
the password from the form history.

---

## 2. The login flow: redirect-to-login

Flow: `GET /admin` → no session → `303 /login` → form → `POST /login` → `303 /admin`.

- `POST /login` validates credentials, sets `request.session["is_admin"] = True`,
  and returns `RedirectResponse("/admin", status_code=303)`.
- On failure: re-render `login.html` with an inline error (better than a bare 403 JSON).
- **303 after every POST** — prevents double-submit on browser reload.
- Never guard `/login` itself: it is the door used to *obtain* the permission.

---

## 3. The dependency gotcha: `return` does NOT short-circuit

**This cost the session a debugging round-trip.** A dependency returning a
`RedirectResponse` does *not* stop the endpoint — FastAPI injects or discards the
return value, and the endpoint runs anyway. Verified experimentally:

```python
def guard(request: Request):
    return RedirectResponse("/login", 303)   # ← looks like a gate...

@app.get("/admin", dependencies=[Depends(guard)])
def admin():
    return {"msg": "YOU ARE IN ADMIN"}       # ← ...but this RAN. 200 OK.
```

**The rule: a dependency only cuts the request via `raise`.**

```python
def require_admin_page(request: Request):
    if not request.session.get("is_admin", False):
        raise HTTPException(status.HTTP_303_SEE_OTHER, headers={"Location": "/login"})

def require_admin_api(request: Request):
    if not request.session.get("is_admin", False):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
```

- `HTTPException(303, headers={"Location": ...})` works as a redirect *and* short-circuits.
- `return RedirectResponse(...)` from the **endpoint itself** is fine — it's only from
  a dependency that `return` is inert.
- Two guards, one criterion: redirect for real navigations (pages), plain 403 for
  Datastar/fetch endpoints (a redirect followed by a fetch silently patches the
  target page's HTML into the DOM — see Session Notes 1, the logout bug).

Usage:

```python
@app.get("/admin", dependencies=[Depends(require_admin_page)])
@app.post("/blog-post-creator-submit-content", dependencies=[Depends(require_admin_api)])
```

`dependencies=[...]` = gatekeeper mode; the return value is never even captured.

---

## 4. SessionMiddleware recap (short version)

```python
app.add_middleware(SessionMiddleware, secret_key=os.environ["SESSION_KEY"])
```

- The cookie lives on the client → **never trust it**. `SessionMiddleware` serializes
  `request.session` into a cookie **signed** (HMAC) with `secret_key`, and verifies
  the signature on the way back. Tampered cookie → session discarded.
- The key enables *authenticity*, not confidentiality: clients can read the cookie's
  contents, but cannot forge changes.
- Analogy: a signed festival wristband — the doorman trusts the organizer's signature,
  not the wearer.
- Consequences: changing `secret_key` invalidates every session (free global logout);
  `secrets.token_hex(32)` at import time regenerates it on every restart/reload —
  fine for dev, annoying at scale. Keep it fixed in the environment.

### Initializing `is_admin`

You don't need to seed it. `request.session.get("is_admin", False)` treats *absence*
as logged-out — the correct semantics. If explicit seeding is wanted, a middleware
with `request.session.setdefault("is_admin", False)` only creates when missing
(a plain `= False` there erases the login on every request — the earlier bug).

---

## 5. The `Secure` cookie flag

```python
SessionMiddleware(..., https_only=True)
```

Adds the `Secure` attribute: the browser only sends the cookie over HTTPS.
Signed cookies are tamper-proof but travel **in cleartext** — readable on the wire.
With `Secure`, the browser refuses to send the cookie over plain HTTP.

- Enable in production (HTTPS behind the proxy).
- Leave off in local dev: on `http://0.0.0.0:8000` the cookie would never be sent
  and login would silently break.
- Typical pattern: set the flag based on an environment variable (`ENV=prod`).

---

## 6. Security audit checklist (result of the review)

Done during the sessions:

- [x] `require_admin_page` / `require_admin_api` on every write route, creator page
      and delete endpoint
- [x] `html.escape()` on all DB-sourced values interpolated into HTML streams
      (title, tags, created_at)
- [x] Login compares username **and** password with `secrets.compare_digest`
- [x] `X-Content-Type-Options` header value fixed (`nosniff` — was misspelled `nosnif`)
- [x] Public JSON dump of the whole blog table removed
- [x] Middleware no longer resets `is_admin` on every request

Remaining, by priority:

1. **Fail-fast credentials**: `os.getenv("ADMIN_PASS", "")` defaults to empty — use
   `os.environ[...]` so a missing env var crashes at startup instead of failing open.
2. **No rate limit on `/login`** — unlimited brute force. (`slowapi`, or nginx
   `limit_req` in front.)
3. **Fixed `SESSION_KEY` in the environment** instead of per-boot `token_hex`.
4. `https_only=True` (plus `same_site="lax"`) once deployed behind HTTPS.
5. Harden CSP: remove `unsafe-eval`, self-host Tailwind/Datastar instead of CDN,
   eventually drop `unsafe-inline` styles (nonces).
6. Production serving: no `reload=True`, `0.0.0.0` behind a reverse proxy (Caddy/nginx)
   handling TLS.
7. Sanitize rendered Markdown (raw HTML inside posts = stored self-XSS) —
   `bleach`/`nh3` allow-list.
8. Escape values in `html_procs.anchor`/`div` once resources come from the DB.
9. Logout should be POST (state change over GET is CSRF-prone; `SameSite=Lax`
   mitigates most of it).
10. Failed login should re-render the form with an inline error, not a JSON 403.

**Rule of thumb from the audit:** auth at the route (`dependencies=[...]`), escape at
the render (`escape()`), fail fast at startup (`os.environ[...]`) — three one-line
habits that eliminate most personal-site vulnerabilities.
