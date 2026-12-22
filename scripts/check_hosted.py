#!/usr/bin/env python3
"""
Check a hosted server after a deploy: it answers its health check, and offers exactly the tools this checkout says a
hosted server should (none that read the server's own disk at a path the caller gives).

  python scripts/check_hosted.py https://mcp.diablo2.org
"""

import asyncio
import json
import sys
import time
import urllib.request

from mcp.server.fastmcp import FastMCP

import d2mcp
from d2mcp.server import http_groups

TRIES, WAIT = 12, 5  # about a minute: flyctl has already waited for the health check


def expected() -> set[str]:
    server = FastMCP("check")
    d2mcp.register(server, groups=http_groups())
    return {t.name for t in asyncio.run(server.list_tools())}


def live(url: str) -> set[str]:
    with urllib.request.urlopen(url + "/healthz", timeout=20) as r:
        r.read()
    request = urllib.request.Request(
        url + "/", data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                 "User-Agent": "d2-mcp-deploy-check"})
    with urllib.request.urlopen(request, timeout=30) as r:
        return {t["name"] for t in json.load(r)["result"]["tools"]}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    url, want, problem = sys.argv[1].rstrip("/"), expected(), ""
    for attempt in range(TRIES):
        if attempt:
            time.sleep(WAIT)
        try:
            got = live(url)
        except (OSError, ValueError, KeyError) as e:
            problem = f"no good answer: {type(e).__name__}: {e}"
            continue
        if got == want:
            print(f"{url} is up with the {len(got)} tools it should have")
            return 0
        problem = f"missing: {sorted(want - got)}; shouldn't be there: {sorted(got - want)}"
    print(f"{url}: {problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
