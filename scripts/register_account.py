"""Add (or refresh) an account in DotPost from a sign-in saved in .secrets/.

    python -m scripts.register_account youtube
    python -m scripts.register_account instagram --power queue
    python -m scripts.register_account x --handle @me

--power drafts (default): what an agent writes for this account waits for your yes in Telegram.
--power queue: agents' posts are scheduled straight away.
Running it again for the same account only replaces the saved sign-in.
The sign-in is encrypted with TOKEN_KEY before it is stored in Supabase.
"""

import argparse
from datetime import datetime, timezone

from scripts._common import dotpost_store, load_secret

ID_KEYS = {"youtube": ("channel_id", "channel_title"), "instagram": ("ig_user_id", "username"),
           "linkedin": ("author_urn", "name"), "x": ("user_id", "username")}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m scripts.register_account")
    parser.add_argument("platform", choices=sorted(ID_KEYS))
    parser.add_argument("--handle", help="how the account shows in DotPost")
    parser.add_argument("--power", choices=["drafts", "queue"], default="drafts")
    args = parser.parse_args(argv)
    creds = load_secret(args.platform)
    id_key, name_key = ID_KEYS[args.platform]
    external_id = creds.get(id_key)
    handle = args.handle or creds.get(name_key) or args.platform
    expires = creds.get("expires_at") if args.platform in ("instagram", "linkedin") else None
    store, cipher = dotpost_store()
    fields = {"credentials_encrypted": cipher.encrypt(creds), "handle": handle,
              "token_expires_at": datetime.fromtimestamp(float(expires), timezone.utc) if expires else None}
    existing = [a for a in store.list_accounts() if a["platform"] == args.platform
                and (external_id and a.get("external_id") == external_id)]
    if existing:
        store.update_account(existing[0]["id"], fields)
        print(f"Updated the sign-in for {args.platform} {handle}.")
    else:
        row = store.create_account({**fields, "platform": args.platform, "external_id": external_id,
                                    "display_name": creds.get(name_key), "agent_power": args.power})
        print(f"Added {args.platform} {handle} ({args.power}). Account id: {row['id']}")


if __name__ == "__main__":
    main()
