"""LinkedIn: OAuth login, token storage, and publishing (text now, images ready for later)."""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import secrets
import threading
import time
import webbrowser
from dataclasses import asdict, dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from . import paths, store
from .config import ACCESS_TOKEN_KEYS, CLIENT_ID_KEYS, CLIENT_SECRET_KEYS, PERSON_URN_KEYS, REDIRECT_KEYS, env

log = logging.getLogger("bot.linkedin")

API = os.environ.get("LINKEDIN_API_BASE", "https://api.linkedin.com")  # override only for tests
AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
SCOPES = "openid profile w_member_social"
DEFAULT_REDIRECT = "http://localhost:8000/callback"
RESERVED = set("|{}@[]()<>#\\*_~")


class LinkedInError(RuntimeError):
    pass


class TokenError(LinkedInError):
    pass


class UncertainPublish(LinkedInError):
    """The request may have reached LinkedIn - do NOT retry automatically (risk of a double post)."""


# ---------------------------------------------------------------- token


@dataclass
class Token:
    access_token: str
    expires_at: float = 0.0  # epoch seconds, 0 = unknown
    person_urn: str = ""
    scope: str = ""
    obtained_at: float = 0.0
    source: str = ""

    def days_left(self) -> float | None:
        if not self.expires_at:
            return None
        return round((self.expires_at - time.time()) / 86400, 1)

    def save(self) -> None:
        paths.DATA.mkdir(parents=True, exist_ok=True)
        d = asdict(self)
        d.pop("source", None)
        d["expires_on"] = date.fromtimestamp(self.expires_at).isoformat() if self.expires_at else ""
        paths.TOKEN_FILE.write_text(json.dumps(d, indent=2), encoding="utf-8")


def _token_from_file(p: Path) -> Token | None:
    try:
        raw = p.read_text(encoding="utf-8-sig").strip()
    except (FileNotFoundError, IsADirectoryError, PermissionError):
        return None
    if not raw:
        return None
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        return Token(access_token=raw.splitlines()[0].strip(), source=str(p)) if len(raw) > 30 else None
    tok = d.get("access_token") or d.get("token") or d.get("accessToken")
    if not tok:
        return None
    exp = float(d.get("expires_at") or 0)
    obtained = float(d.get("obtained_at") or d.get("created_at") or 0)
    if not exp and d.get("expires_in"):
        base = obtained or p.stat().st_mtime
        exp = base + float(d["expires_in"])
    return Token(
        access_token=tok, expires_at=exp, obtained_at=obtained,
        person_urn=d.get("person_urn") or d.get("author_urn") or d.get("urn") or "",
        scope=d.get("scope", ""), source=str(p),
    )


def load_token() -> Token | None:
    for p in [paths.TOKEN_FILE, *paths.LEGACY_TOKEN_FILES]:
        t = _token_from_file(p)
        if t:
            break
    else:
        t = None
        raw = env(*ACCESS_TOKEN_KEYS)
        if raw:
            t = Token(access_token=raw, source=".env")
    if t and not t.person_urn:
        t.person_urn = env(*PERSON_URN_KEYS) or ""
    return t


def _headers(token: str, version: str | None = None) -> dict:
    h = {"Authorization": f"Bearer {token}", "X-Restli-Protocol-Version": "2.0.0", "Content-Type": "application/json"}
    if version:
        h["LinkedIn-Version"] = version
    return h


def fetch_person_urn(token: Token) -> str:
    if token.person_urn:
        return token.person_urn if token.person_urn.startswith("urn:") else f"urn:li:person:{token.person_urn}"
    r = requests.get(f"{API}/v2/userinfo", headers={"Authorization": f"Bearer {token.access_token}"}, timeout=30)
    if r.status_code == 401:
        raise TokenError("LinkedIn token is expired or invalid. Run:  python main.py auth")
    if r.ok and r.json().get("sub"):
        urn = f"urn:li:person:{r.json()['sub']}"
    else:
        r2 = requests.get(f"{API}/v2/me", headers={"Authorization": f"Bearer {token.access_token}"}, timeout=30)
        if not r2.ok or not r2.json().get("id"):
            raise LinkedInError(
                "Could not read your LinkedIn member id. Add the 'Sign In with LinkedIn using OpenID Connect' product "
                "to your LinkedIn app and run `python main.py auth` again, or put LINKEDIN_PERSON_URN=urn:li:person:XXXX in .env."
            )
        urn = f"urn:li:person:{r2.json()['id']}"
    token.person_urn = urn
    if token.source in ("", str(paths.TOKEN_FILE)):
        token.save()
    return urn


def check_token(token: Token) -> dict:
    """Live check against LinkedIn. Returns {'ok': bool, 'name': str, 'error': str}."""
    try:
        r = requests.get(f"{API}/v2/userinfo", headers={"Authorization": f"Bearer {token.access_token}"}, timeout=30)
    except requests.RequestException as e:
        return {"ok": False, "error": f"network: {e}"}
    if r.status_code == 401:
        return {"ok": False, "error": "token expired or revoked"}
    if r.ok:
        j = r.json()
        return {"ok": True, "name": j.get("name", ""), "sub": j.get("sub", ""), "picture": j.get("picture", "")}
    return {"ok": True, "name": "", "error": f"userinfo returned {r.status_code} (posting may still work)"}


# ---------------------------------------------------------------- OAuth login


def run_auth_flow(interactive: bool = True) -> Token:
    client_id, client_secret = env(*CLIENT_ID_KEYS), env(*CLIENT_SECRET_KEYS)
    redirect = env(*REDIRECT_KEYS, default=DEFAULT_REDIRECT)
    if not client_id or not client_secret:
        raise LinkedInError("LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET are missing in .env (see .env.example).")
    state = secrets.token_urlsafe(16)
    url = AUTH_URL + "?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "state": state, "scope": SCOPES,
    })
    result: dict = {}
    u = urlparse(redirect)
    server = None
    if u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1"):

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = parse_qs(urlparse(self.path).query)
                if "code" in q or "error" in q:
                    result.update({k: v[0] for k, v in q.items()})
                    msg = "LinkedIn connected. You can close this tab." if "code" in q else f"Login failed: {q.get('error_description', q.get('error'))}"
                else:
                    msg = "Waiting for LinkedIn..."
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(f"<html><body style='font-family:sans-serif;padding:40px'><h2>{msg}</h2></body></html>".encode())

            def log_message(self, *a):
                pass

        try:
            server = HTTPServer((u.hostname, u.port or 80), Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
        except OSError as e:
            print(f"(Could not listen on {u.hostname}:{u.port} - {e}. You'll paste the URL manually.)")
            server = None

    print("\nOpening LinkedIn in your browser. Log in and click 'Allow'.")
    print("If the browser doesn't open, copy this link into it:\n\n" + url + "\n")
    webbrowser.open(url)
    if server:
        deadline = time.time() + 300
        while time.time() < deadline and not result:
            time.sleep(0.5)
        server.shutdown()
    if not result:
        if not interactive:
            raise LinkedInError("No answer from LinkedIn within 5 minutes. Try Connect LinkedIn again.")
        pasted = input("Paste the FULL address you were redirected to (starts with your redirect URL): ").strip()
        result.update({k: v[0] for k, v in parse_qs(urlparse(pasted).query).items()})
    if "error" in result:
        raise LinkedInError(f"LinkedIn login failed: {result.get('error_description') or result['error']}")
    if result.get("state") != state:
        raise LinkedInError("Security check failed (state mismatch). Run `python main.py auth` again.")
    r = requests.post(TOKEN_URL, data={
        "grant_type": "authorization_code", "code": result["code"], "redirect_uri": redirect,
        "client_id": client_id, "client_secret": client_secret,
    }, timeout=30)
    if not r.ok:
        raise LinkedInError(f"Token exchange failed ({r.status_code}): {r.text[:300]}")
    j = r.json()
    now = time.time()
    tok = Token(access_token=j["access_token"], expires_at=now + float(j.get("expires_in", 5184000)),
                scope=j.get("scope", ""), obtained_at=now, source=str(paths.TOKEN_FILE))
    tok.save()
    try:
        fetch_person_urn(tok)
    except LinkedInError as e:
        print(f"Warning: {e}")
    return tok


# ---------------------------------------------------------------- text formatting


def escape_little_text(text: str) -> str:
    """LinkedIn Posts API 'little text' format: escape reserved characters, keep #hashtags clickable.
    Without this, a post with ( ) or _ gets cut off or rejected."""
    import re

    out, pos = [], 0
    esc = lambda s: "".join("\\" + ch if ch in RESERVED else ch for ch in s)  # noqa: E731
    for m in re.finditer(r"(?<![\w#])#([A-Za-z][A-Za-z0-9_]*)", text):
        out.append(esc(text[pos : m.start()]))
        out.append("{hashtag|\\#|" + esc(m.group(1)) + "}")
        pos = m.end()
    out.append(esc(text[pos:]))
    return "".join(out)


def post_url(urn: str) -> str:
    return f"https://www.linkedin.com/feed/update/{urn}/"


# ---------------------------------------------------------------- publishing


def _candidate_versions(cfg: dict) -> list[str]:
    want = str(cfg["linkedin"].get("api_version") or "auto").strip()
    out: list[str] = []
    if want and want != "auto":
        out.append(want)
    cached = store.load_state().get("linkedin_version_ok")
    if cached:
        out.append(cached)
    y, m = date.today().year, date.today().month
    for _ in range(14):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y}{m:02d}")
    seen, uniq = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


def _remember_version(v: str) -> None:
    st = store.load_state()
    if st.get("linkedin_version_ok") != v:
        st["linkedin_version_ok"] = v
        store.save_state(st)


def _upload(kind: str, token: Token, author: str, version: str, file_path: Path) -> str:
    """kind = 'images' or 'documents'. Returns the media URN (urn:li:image:... / urn:li:document:...)."""
    r = requests.post(f"{API}/rest/{kind}?action=initializeUpload", headers=_headers(token.access_token, version),
                      json={"initializeUploadRequest": {"owner": author}}, timeout=30)
    if not r.ok:
        raise LinkedInError(f"{kind[:-1].title()} upload init failed ({r.status_code}): {r.text[:300]}")
    v = r.json()["value"]
    ctype = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
    up = requests.put(v["uploadUrl"], data=file_path.read_bytes(),
                      headers={"Authorization": f"Bearer {token.access_token}", "Content-Type": ctype}, timeout=180)
    if up.status_code not in (200, 201):
        raise LinkedInError(f"{kind[:-1].title()} upload failed ({up.status_code}): {up.text[:300]}")
    return v.get("image") or v.get("document")


def publish(text: str, cfg: dict, image_path: str | None = None, alt_text: str = "",
            document_path: str | None = None, document_title: str = "", dry_run: bool = False) -> dict:
    """Publish a post (text, or text + image, or text + PDF carousel). Returns {'urn', 'url', 'api', 'version'}."""
    token = load_token()
    if not token:
        raise TokenError("No LinkedIn token found. Run:  python main.py auth")
    left = token.days_left()
    if left is not None and left <= 0:
        raise TokenError("Your LinkedIn token has expired (they last 60 days). Run:  python main.py auth")
    author = fetch_person_urn(token)
    commentary = escape_little_text(text)
    payload = {
        "author": author,
        "commentary": commentary,
        "visibility": cfg["linkedin"].get("visibility", "PUBLIC"),
        "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    media_kind, media_file = None, None
    if document_path:
        media_kind, media_file = "documents", Path(document_path)
    elif image_path:
        media_kind, media_file = "images", Path(image_path)
    if media_file is not None and not media_file.is_absolute():
        media_file = paths.ROOT / media_file
    if dry_run:
        if media_kind:
            payload["content"] = {"media": {"id": f"urn:li:{media_kind[:-1]}:DRYRUN", "title": document_title or media_file.name}}
        return {"urn": "urn:li:share:DRYRUN", "url": "(dry run - nothing posted)", "api": "dry_run", "version": "-", "payload": payload}

    versions = _candidate_versions(cfg)
    media_urn = None
    last = ""
    forbidden = 0
    for v in versions:
        if media_kind and media_urn is None:
            try:
                media_urn = _upload(media_kind, token, author, v, media_file)
                if media_kind == "documents":
                    payload["content"] = {"media": {"id": media_urn, "title": (document_title or media_file.stem)[:200]}}
                else:
                    payload["content"] = {"media": {"id": media_urn, "altText": alt_text[:4000]}}
            except LinkedInError as e:
                if "(426)" in str(e) or "version" in str(e).lower():
                    continue
                raise
        try:
            r = requests.post(f"{API}/rest/posts", headers=_headers(token.access_token, v), json=payload, timeout=45)
        except requests.Timeout:
            raise UncertainPublish("LinkedIn did not answer in time. The post MAY have gone live - check your profile before retrying.")
        except requests.RequestException as e:
            raise LinkedInError(f"Network error talking to LinkedIn: {e}")
        if r.status_code in (200, 201):
            urn = r.headers.get("x-restli-id") or r.headers.get("x-linkedin-id") or (r.json().get("id") if r.text else "")
            _remember_version(v)
            return {"urn": urn, "url": post_url(urn) if urn else "", "api": "rest/posts", "version": v}
        body = r.text[:400]
        last = f"{r.status_code}: {body}"
        if r.status_code == 401:
            raise TokenError("LinkedIn rejected the token (expired or revoked). Run:  python main.py auth")
        if r.status_code == 426 or "VERSION" in body.upper():
            log.info("LinkedIn-Version %s not accepted, trying an older one", v)
            continue
        if r.status_code == 403:
            forbidden += 1
            if forbidden >= 3:
                break  # not a version problem - try the legacy endpoint below
            continue
        if r.status_code >= 500:
            raise UncertainPublish(f"LinkedIn server error {last}. Check your profile before retrying.")
        raise LinkedInError(f"LinkedIn refused the post ({last})")

    if media_kind:
        raise LinkedInError(f"Could not publish the {media_kind[:-1]} post via the Posts API ({last}).")
    # Legacy UGC endpoint (still accepted for member text posts on many apps)
    ugc = {
        "author": author,
        "lifecycleState": "PUBLISHED",
        "specificContent": {"com.linkedin.ugc.ShareContent": {"shareCommentary": {"text": text}, "shareMediaCategory": "NONE"}},
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": cfg["linkedin"].get("visibility", "PUBLIC")},
    }
    try:
        r = requests.post(f"{API}/v2/ugcPosts", headers=_headers(token.access_token), json=ugc, timeout=45)
    except requests.Timeout:
        raise UncertainPublish("LinkedIn did not answer in time. The post MAY have gone live - check before retrying.")
    if r.status_code in (200, 201):
        urn = r.headers.get("x-restli-id") or (r.json().get("id") if r.text else "")
        return {"urn": urn, "url": post_url(urn) if urn else "", "api": "v2/ugcPosts", "version": "-"}
    if r.status_code == 401:
        raise TokenError("LinkedIn rejected the token (expired or revoked). Run:  python main.py auth")
    if r.status_code == 403:
        raise LinkedInError(
            "LinkedIn says this token can't post (403). Make sure your app has the 'Share on LinkedIn' product, "
            "then run `python main.py auth` again so the new token includes w_member_social. Details: " + (last or r.text[:300])
        )
    raise LinkedInError(f"LinkedIn refused the post. Posts API: {last} | ugcPosts: {r.status_code} {r.text[:300]}")
