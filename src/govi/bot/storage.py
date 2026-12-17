"""What the bot keeps on disk (data/bot/, not in git). No names, and no plain user ids.

- users.json: each user's language, keyed by a salted hash of their Telegram id.
- usage.jsonl: one line per question, with no user key at all.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
from pathlib import Path

from govi.config import ROOT

BOT_DIR = ROOT / "data" / "bot"


class Storage:
    def __init__(self, directory: Path = BOT_DIR):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._users_file = self.dir / "users.json"
        self._usage_file = self.dir / "usage.jsonl"
        salt = self.dir / "salt"
        if not salt.exists():
            salt.write_text(secrets.token_hex(32), encoding="ascii")
        self._salt = bytes.fromhex(salt.read_text(encoding="ascii").strip())
        self._users: dict[str, str] = (
            json.loads(self._users_file.read_text(encoding="utf-8"))
            if self._users_file.exists() else {})

    def _key(self, user_id: int) -> str:
        return hmac.new(self._salt, str(user_id).encode(), hashlib.sha256).hexdigest()

    def language(self, user_id: int) -> str | None:
        return self._users.get(self._key(user_id))

    def set_language(self, user_id: int, lang: str) -> None:
        self._users[self._key(user_id)] = lang
        tmp = self._users_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._users), encoding="utf-8")
        tmp.replace(self._users_file)

    def log_usage(self, language: str, outcome: str, crop: str | None = None,
                  kind: str | None = None, market: str | None = None) -> None:
        """outcome: answered | no_recent_price | suggested | not_modelled | other_banana |
        unknown.
        The typed text is never stored: it could contain a name or a phone number."""
        row = {"time": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
               "crop": crop, "type": kind, "market": market, "language": language,
               "outcome": outcome}
        with self._usage_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
