"""Fetch Instagram Insights & public competitor stats via the official Meta Graph API.

Supports both:
- Instagram API with Instagram Login (https://graph.instagram.com/v22.0)
- Instagram Graph API with Facebook Login (https://graph.facebook.com/v22.0)

Security:
- Reads credentials from `.env` or environment variables only.
- Never prints or logs access tokens or app secrets.
- Distinguishes unavailable metrics (None / N/A) from actual 0 values.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import PROJECT_ROOT, ensure_work_dir

ENV_PATH = PROJECT_ROOT / ".env"
DEFAULT_API_BASE = "https://graph.instagram.com/v22.0"


class InstagramAPIError(RuntimeError):
    """Structured error from Meta/Instagram Graph API (never includes secrets)."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_code: int | None = None,
        is_token_error: bool = False,
        is_rate_limit: bool = False,
        is_permission_error: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.is_token_error = is_token_error
        self.is_rate_limit = is_rate_limit
        self.is_permission_error = is_permission_error


def load_env(path: Path = ENV_PATH) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def is_configured() -> bool:
    env = load_env()
    token = os.environ.get("IG_ACCESS_TOKEN") or env.get("IG_ACCESS_TOKEN", "")
    return bool(token and token != "paste_your_token_here")


def get_config() -> tuple[str, str, str, str]:
    env = load_env()
    token = os.environ.get("IG_ACCESS_TOKEN") or env.get("IG_ACCESS_TOKEN", "")
    user_id = os.environ.get("IG_USER_ID") or env.get("IG_USER_ID", "")
    app_secret = os.environ.get("IG_APP_SECRET") or env.get("IG_APP_SECRET", "")
    api_base = (os.environ.get("IG_API_BASE") or env.get("IG_API_BASE") or DEFAULT_API_BASE).rstrip("/")

    if not token or token == "paste_your_token_here":
        raise InstagramAPIError(
            "Instagram is not connected (missing IG_ACCESS_TOKEN in .env). "
            "See INSTAGRAM_SETUP.md to connect your Creator/Business account.",
            is_token_error=True,
        )
    return token, user_id, app_secret, api_base


def get_auth_flow_name(api_base: str) -> str:
    return "Facebook Login (graph.facebook.com)" if "graph.facebook.com" in api_base.lower() else "Instagram Login (graph.instagram.com)"


def api_get(url: str, params: dict[str, str]) -> dict[str, Any]:
    full_url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(full_url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        err_code: int | None = None
        err_msg = body
        try:
            err_obj = json.loads(body).get("error", {})
            err_msg = err_obj.get("message", body)
            err_code = err_obj.get("code")
        except json.JSONDecodeError:
            pass

        is_tok = exc.code == 401 or err_code in {190, 102} or "token" in err_msg.lower()
        is_rl = exc.code == 429 or err_code in {4, 17, 32, 613} or "rate limit" in err_msg.lower()
        is_perm = exc.code == 403 or err_code in {10, 200, 230} or "permission" in err_msg.lower()
        raise InstagramAPIError(
            f"Instagram API error ({exc.code}): {err_msg}",
            status_code=exc.code,
            error_code=err_code,
            is_token_error=is_tok,
            is_rate_limit=is_rl,
            is_permission_error=is_perm,
        ) from exc
    except urllib.error.URLError as exc:
        raise InstagramAPIError(f"Network error contacting Instagram API: {exc.reason}") from exc


def resolve_user_id(api_base: str, token: str, configured_id: str) -> str:
    if configured_id:
        return configured_id
    me = api_get(f"{api_base}/me", {"fields": "user_id,id,username", "access_token": token})
    uid = me.get("user_id") or me.get("id")
    if not uid:
        raise InstagramAPIError("Could not resolve Instagram User ID from /me.")
    return str(uid)


def fetch_profile() -> dict[str, Any]:
    token, user_id, _, api_base = get_config()
    uid = resolve_user_id(api_base, token, user_id)
    profile = api_get(
        f"{api_base}/{uid}",
        {
            "fields": "id,user_id,username,name,account_type,followers_count,follows_count,media_count",
            "access_token": token,
        },
    )
    out_path = ensure_work_dir() / "ig_profile.json"
    out_path.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    return profile


def fetch_account_insights(period: str = "day") -> dict[str, int | None]:
    """Fetch supported account-level insights; unavailable metrics return None (never 0)."""
    token, user_id, _, api_base = get_config()
    uid = resolve_user_id(api_base, token, user_id)
    result: dict[str, int | None] = {"reach": None, "profile_views": None, "follower_count": None}
    try:
        data = api_get(
            f"{api_base}/{uid}/insights",
            {"metric": "reach,profile_views,follower_count", "period": period, "access_token": token},
        )
        for item in data.get("data", []):
            name = item.get("name")
            vals = item.get("values") or []
            if name in result and vals and vals[-1].get("value") is not None:
                result[name] = int(vals[-1]["value"])
    except InstagramAPIError:
        pass
    return result


def fetch_media_insights(api_base: str, token: str, media_id: str) -> dict[str, int | None]:
    """Query v22+ media insights; unavailable metrics remain None (never fabricated as 0)."""
    metrics = "views,reach,saved,shares,likes,comments"
    parsed: dict[str, int | None] = {m: None for m in metrics.split(",")}
    try:
        data = api_get(
            f"{api_base}/{media_id}/insights",
            {"metric": metrics, "access_token": token},
        )
    except InstagramAPIError:
        return parsed

    for item in data.get("data", []):
        name = item.get("name")
        vals = item.get("values") or []
        if name in parsed and vals and vals[0].get("value") is not None:
            parsed[name] = int(vals[0]["value"])
    return parsed


def fetch_posts(limit: int = 25, include_insights: bool = True) -> list[dict[str, Any]]:
    token, user_id, _, api_base = get_config()
    uid = resolve_user_id(api_base, token, user_id)
    items: list[dict[str, Any]] = []
    next_url: str | None = f"{api_base}/{uid}/media"
    params: dict[str, str] | None = {
        "fields": "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count",
        "limit": str(min(50, max(1, int(limit)))),
        "access_token": token,
    }

    while next_url and len(items) < limit:
        if params is not None:
            resp = api_get(next_url, params)
            params = None
        else:
            req = urllib.request.Request(next_url, headers={"Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    resp = json.loads(r.read().decode("utf-8"))
            except Exception:
                break
        batch = resp.get("data", [])
        if not batch:
            break
        items.extend(batch)
        next_url = resp.get("paging", {}).get("next")

    items = items[:limit]
    enriched: list[dict[str, Any]] = []
    for post in items:
        insights = fetch_media_insights(api_base, token, post["id"]) if include_insights else {}
        likes = post.get("like_count")
        comments = post.get("comments_count")
        reach = insights.get("reach") if insights else None
        eng_rate: float | None = None
        if reach and reach > 0 and likes is not None and comments is not None:
            saves = insights.get("saved") or 0
            shares = insights.get("shares") or 0
            eng_rate = round(((likes + comments + saves + shares) / reach) * 100.0, 2)
        enriched.append({**post, "insights": insights, "engagement_rate_pct": eng_rate})

    out_path = ensure_work_dir() / "ig_my_posts.json"
    out_path.write_text(json.dumps(enriched, indent=2, ensure_ascii=False), encoding="utf-8")
    return enriched


def fetch_competitor(username: str, limit: int = 15) -> dict[str, Any]:
    token, user_id, _, api_base = get_config()
    uid = resolve_user_id(api_base, token, user_id)
    handle = username.lstrip("@").strip()
    if not handle:
        raise ValueError("Enter a valid public Creator/Business username.")
    fields = (
        f"business_discovery.username({handle})"
        f"{{username,name,followers_count,media_count,biography,"
        f"media.limit({limit}){{caption,media_type,media_product_type,like_count,comments_count,timestamp,permalink}}}}"
    )
    resp = api_get(f"{api_base}/{uid}", {"fields": fields, "access_token": token})
    bd = resp.get("business_discovery", {})
    out_path = ensure_work_dir() / f"ig_competitor_{handle}.json"
    out_path.write_text(json.dumps(bd, indent=2, ensure_ascii=False), encoding="utf-8")
    return bd


def _fmt_metric(val: Any) -> str:
    return "N/A" if val is None else str(val)


def cmd_profile(args: argparse.Namespace) -> None:
    profile = fetch_profile()
    print(json.dumps(profile, indent=2, ensure_ascii=False))


def cmd_posts(args: argparse.Namespace) -> None:
    enriched = fetch_posts(limit=args.limit, include_insights=not args.no_insights)
    enriched.sort(
        key=lambda p: (
            (p.get("insights", {}).get("views") or -1),
            (p.get("like_count") or 0) + (p.get("comments_count") or 0),
        ),
        reverse=True,
    )
    print(f"Fetched {len(enriched)} posts\n")
    print(f"{'TYPE':<10} {'VIEWS':>8} {'REACH':>8} {'LIKES':>6} {'SAVED':>6} {'SHARES':>6}  CAPTION")
    print("-" * 92)
    for p in enriched:
        ins = p.get("insights", {})
        kind = (p.get("media_product_type") or p.get("media_type") or "")[:10]
        cap = (p.get("caption") or "").replace("\n", " ")[:36]
        print(
            f"{kind:<10} "
            f"{_fmt_metric(ins.get('views')):>8} "
            f"{_fmt_metric(ins.get('reach')):>8} "
            f"{_fmt_metric(p.get('like_count')):>6} "
            f"{_fmt_metric(ins.get('saved')):>6} "
            f"{_fmt_metric(ins.get('shares')):>6}  {cap}"
        )


def cmd_competitor(args: argparse.Namespace) -> None:
    bd = fetch_competitor(args.username, limit=args.limit)
    posts = bd.get("media", {}).get("data", [])
    posts.sort(key=lambda p: (p.get("like_count") or 0) + (p.get("comments_count") or 0), reverse=True)
    print(f"@{bd.get('username', args.username)} | {bd.get('followers_count', 'N/A')} followers | {bd.get('media_count', 'N/A')} posts\n")
    print(f"{'TYPE':<10} {'LIKES':>8} {'COMMENTS':>8}  CAPTION")
    print("-" * 78)
    for p in posts:
        kind = (p.get("media_product_type") or p.get("media_type") or "")[:10]
        cap = (p.get("caption") or "").replace("\n", " ")[:44]
        print(f"{kind:<10} {_fmt_metric(p.get('like_count')):>8} {_fmt_metric(p.get('comments_count')):>8}  {cap}")


def cmd_exchange(args: argparse.Namespace) -> None:
    token, _, app_secret, api_base = get_config()
    if not app_secret:
        raise InstagramAPIError("Add IG_APP_SECRET to .env first (Meta App Dashboard -> App Settings -> Basic).")
    if "graph.facebook.com" in api_base.lower():
        raise InstagramAPIError(
            "Facebook Login token exchange requires your Meta App ID (`fb_exchange_token`). "
            "Use Meta Graph API Explorer or switch IG_API_BASE to graph.instagram.com/v22.0 for Instagram Login."
        )
    data = api_get(
        "https://graph.instagram.com/access_token",
        {"grant_type": "ig_exchange_token", "client_secret": app_secret, "access_token": token},
    )
    days = round(int(data.get("expires_in", 0)) / 86400, 1)
    print(f"Success! Long-lived token expires in ~{days} days. Save it to IG_ACCESS_TOKEN in .env:")
    print(data.get("access_token", ""))


def cmd_refresh(args: argparse.Namespace) -> None:
    token, _, _, api_base = get_config()
    if "graph.facebook.com" in api_base.lower():
        raise InstagramAPIError("ig_refresh_token only applies to Instagram Login tokens (graph.instagram.com).")
    data = api_get(
        "https://graph.instagram.com/refresh_access_token",
        {"grant_type": "ig_refresh_token", "access_token": token},
    )
    days = round(int(data.get("expires_in", 0)) / 86400, 1)
    print(f"Refreshed! New token expires in ~{days} days. Update IG_ACCESS_TOKEN in .env:")
    print(data.get("access_token", ""))


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Instagram insights via the official Graph API.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("profile", help="Show your Instagram profile summary.").set_defaults(func=cmd_profile)

    p_posts = sub.add_parser("posts", help="Fetch your recent posts/Reels and insights.")
    p_posts.add_argument("--limit", type=int, default=25)
    p_posts.add_argument("--no-insights", action="store_true")
    p_posts.set_defaults(func=cmd_posts)

    p_comp = sub.add_parser("competitor", help="Fetch public posts of another Creator/Business account.")
    p_comp.add_argument("username")
    p_comp.add_argument("--limit", type=int, default=15)
    p_comp.set_defaults(func=cmd_competitor)

    sub.add_parser("exchange", help="Exchange 1-hour token for 60-day token.").set_defaults(func=cmd_exchange)
    sub.add_parser("refresh", help="Refresh existing 60-day token.").set_defaults(func=cmd_refresh)

    args = parser.parse_args()
    try:
        args.func(args)
    except InstagramAPIError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
