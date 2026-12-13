"""Turn a short-lived Meta user token into long-lived Instagram credentials.

1. In Graph API Explorer pick your DotPost app, add the permissions listed in
   docs/SETUP.md, press Generate Access Token and copy it.
2. Run:  python -m scripts.instagram_auth
Saves .secrets/instagram.json with a page token (does not expire while you stay
an admin of the page) and your Instagram professional account id.
"""

import getpass

import httpx

from scripts._common import save_secret, settings


def main():
    s = settings()
    if not s.meta_app_id or not s.meta_app_secret:
        raise SystemExit("Set META_APP_ID and META_APP_SECRET in .env first (docs/SETUP.md, part 2).")
    base = f"https://graph.facebook.com/{s.meta_graph_version}"
    short = getpass.getpass("Paste the Graph API Explorer token (input hidden): ").strip()
    r = httpx.get(f"{base}/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": s.meta_app_id,
        "client_secret": s.meta_app_secret, "fb_exchange_token": short})
    r.raise_for_status()
    long_user = r.json()["access_token"]
    pages = httpx.get(f"{base}/me/accounts", params={
        "fields": "id,name,access_token,instagram_business_account{id,username}",
        "access_token": long_user}).json().get("data", [])
    linked = [p for p in pages if p.get("instagram_business_account")]
    if not linked:
        raise SystemExit("No Facebook Page with a linked Instagram professional account was found. "
                         "Check the page link and that you ticked the page when granting access.")
    for i, p in enumerate(linked):
        print(f"{i + 1}. {p['name']} -> @{p['instagram_business_account'].get('username')}")
    pick = linked[0] if len(linked) == 1 else linked[int(input("Which one? ")) - 1]
    ig = pick["instagram_business_account"]
    path = save_secret("instagram", {
        "access_token": pick["access_token"],
        "page_id": pick["id"],
        "ig_user_id": ig["id"],
        "username": ig.get("username"),
    })
    print(f"Saved {path} for @{ig.get('username')}.")


if __name__ == "__main__":
    main()
