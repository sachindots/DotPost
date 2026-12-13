"""Find your Telegram chat id and send a test alert.

1. Put TELEGRAM_BOT_TOKEN in .env.  2. Send /start to your bot in Telegram.
3. Run:  python -m scripts.telegram_setup
"""

import httpx

from scripts._common import settings


def main():
    s = settings()
    if not s.telegram_bot_token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env first (docs/SETUP.md, part 3).")
    base = f"https://api.telegram.org/bot{s.telegram_bot_token}"
    chat_id = s.telegram_chat_id
    if not chat_id:
        updates = httpx.get(f"{base}/getUpdates").json().get("result", [])
        chats = {u["message"]["chat"]["id"]: u["message"]["chat"].get("first_name", "")
                 for u in updates if "message" in u}
        if not chats:
            raise SystemExit("No messages yet. Send /start to your bot, then run this again.")
        for cid, name in chats.items():
            print(f"chat id {cid} ({name})")
        chat_id = str(next(iter(chats)))
        print(f"\nAdd this line to .env:\nTELEGRAM_CHAT_ID={chat_id}")
    r = httpx.post(f"{base}/sendMessage", json={"chat_id": chat_id, "text": "DotPost test alert: Telegram works."})
    r.raise_for_status()
    print("Test alert sent.")


if __name__ == "__main__":
    main()
