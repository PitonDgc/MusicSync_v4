"""Общие HTTP-хелперы провайдеров (urllib, таймауты, ретраи)."""
import json
import time
import urllib.parse
import urllib.request

USER_AGENT = "MusicSyncPlayer/1.0 (personal music player)"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _retry_delay(attempt):
    time.sleep(1.5 * (attempt + 1))


def fetch_json(url, timeout=15, ua=USER_AGENT, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as exc:
            last = exc
            if attempt < retries:
                _retry_delay(attempt)
    raise last


def fetch_text(url, timeout=15, ua=USER_AGENT, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as exc:
            last = exc
            if attempt < retries:
                _retry_delay(attempt)
    raise last


def download_image(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Referer": "https://www.deezer.com",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()
