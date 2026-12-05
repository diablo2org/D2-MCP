# Hosting on Fly.io

1. `flyctl apps create <app>` and `flyctl volumes create d2mcp_data --size 5 --region <region> -a <app>`; set `app`
   and `D2MCP_ALLOWED_HOSTS` in fly.toml.
2. From the repository root: `flyctl deploy --config deploy/fly/fly.toml --dockerfile deploy/fly/Dockerfile .`
3. Put your data on the volume with `flyctl ssh sftp shell`: `gamedata/` (from `python -m d2mcp.tables import`),
   `animdata/` (breakpoints), `internals/` (the function index) and `decomp/` (Ghidra output). The knowledge base
   and the code sources download themselves on first start.
4. For your own domain: `flyctl certs add <host>` and a CNAME to `<app>.fly.dev`.

Clients connect to `https://<host>/mcp`.
