from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from app.config import GITHUB_RELEASE_API, GITHUB_RELEASES_API


RKE2_VERSION_RE = re.compile(r"\bv?1\.\d+\.\d+\+rke2r\d+\b")
RANCHER_STABLE_RE = re.compile(r"^v\d+\.\d+\.\d+$")


@dataclass
class Cache:
    get: Any
    set: Any


def to_prime_gc_version(version: str) -> str:
    clean = version.strip()
    if clean.endswith("-ent"):
        return clean
    return f"{clean}-ent"


def rancher_minor(version: str) -> str:
    match = re.match(r"v?(\d+)\.(\d+)", version)
    if not match:
        return "2.13"
    return f"{match.group(1)}.{match.group(2)}"


def prime_chart_repo(rancher_type: str, rancher_version: str) -> str:
    if rancher_type == "prime-gc":
        return f"https://charts.rancher.cn/{rancher_minor(rancher_version)}-prime/latest"
    return "https://charts.rancher.com/server-charts/prime"


def fetch_json(url: str, timeout: int = 10) -> Any:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def list_rancher_versions(rancher_type: str, cache: Cache, limit: int = 40) -> list[str]:
    cache_key = f"rancher_versions:{rancher_type}"
    try:
        releases = fetch_json(f"{GITHUB_RELEASES_API}?per_page=100")
        versions = [
            item["tag_name"]
            for item in releases
            if RANCHER_STABLE_RE.match(item.get("tag_name", "")) and not item.get("draft")
        ][:limit]
        if rancher_type == "prime-gc":
            versions = [to_prime_gc_version(version) for version in versions]
        cache.set(cache_key, {"versions": versions, "updated_at": int(time.time())})
        return versions
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        cached = cache.get(cache_key)
        if cached and cached.get("versions"):
            return list(cached["versions"])
        return []


def parse_rke2_versions(text: str) -> list[str]:
    versions = sorted(set(RKE2_VERSION_RE.findall(text)))
    return versions


def list_rke2_versions(rancher_version: str, cache: Cache) -> dict[str, Any]:
    tag = rancher_version.replace("-ent", "")
    cache_key = f"rke2_versions:{tag}"
    try:
        release = fetch_json(GITHUB_RELEASE_API.format(tag=tag))
        text = "\n".join(
            str(part)
            for part in [release.get("name", ""), release.get("body", "")]
        )
        versions = parse_rke2_versions(text)
        payload = {"versions": versions, "default": versions[-1] if versions else "", "updated_at": int(time.time())}
        cache.set(cache_key, payload)
        return payload
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        cached = cache.get(cache_key)
        if cached:
            return cached
        return {"versions": [], "default": "", "updated_at": None}

