"""Which `url` files to download, and from which hosts: one policy for LL and the app.

A host is named as seriessource names it (`ss.Url.host`): lower case,
punycode for a non-ASCII name. A host's decision is the user's, kept by
seriessource (`ss.downloads`); Blocked beats Allowed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

import seriessource as ss

ALLOWED = "allow"
BLOCKED = "block"

# (dataset title or id, the file it names)
Wanted = tuple[str, ss.Url]


@dataclass
class HostPlan:
    """The files not downloaded yet, by host, sorted by the host's decision."""

    blocked: dict[str, list[Wanted]] = field(default_factory=dict)
    allowed: dict[str, list[Wanted]] = field(default_factory=dict)
    to_ask: dict[str, list[Wanted]] = field(default_factory=dict)

    def approved(self, *, also_to_ask: bool) -> list[Wanted]:
        """What to download: the Allowed hosts' files, and with `also_to_ask`
        (the reader said yes, or LL was given --allow-downloads) the files of
        the hosts with no decision."""
        buckets = [self.allowed, self.to_ask] if also_to_ask else [self.allowed]
        return [item for bucket in buckets for items in bucket.values() for item in items]


def plan(wanted: Iterable[Wanted]) -> HostPlan:
    """Sort the files of `wanted` not yet downloaded, once each, by their host's decision."""
    decisions = ss.downloads.decisions()
    result = HostPlan()
    seen: set[str] = set()
    for item in wanted:
        url = item[1]
        if url.sha256 in seen or url.downloaded():
            continue
        seen.add(url.sha256)
        decision = decisions.get(url.host)
        bucket = result.blocked if decision == BLOCKED else result.allowed if decision == ALLOWED else result.to_ask
        bucket.setdefault(url.host, []).append(item)
    return result


def consent_decisions(download: bool, remembered_hosts: list[str]) -> dict[str, str]:
    """What the consent question's answer remembers: only for the hosts ticked, exact hosts only."""
    decision = ALLOWED if download else BLOCKED
    return {host: decision for host in remembered_hosts}
