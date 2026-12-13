"""Print fresh random values for TOKEN_KEY, AGENT_API_KEY and JOB_SECRET."""

import secrets

from cryptography.fernet import Fernet

print(f"TOKEN_KEY={Fernet.generate_key().decode()}")
print(f"AGENT_API_KEY={secrets.token_urlsafe(32)}")
print(f"JOB_SECRET={secrets.token_urlsafe(32)}")
print("\nPaste these into .env. Keep TOKEN_KEY safe: losing it means connecting every account again.")
