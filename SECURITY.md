# Security

Echoes Driver runs an HTTP server **inside Fusion 360's process** so that scripts and
agents can build geometry. One route, `POST /api/exec`, runs Python that the caller
sends. Treat the server as a local remote-control for your CAD session.

## Threat model

| Threat | Mitigation |
|---|---|
| Another machine on the network calls the API | The server binds to `127.0.0.1` only |
| A web page in your browser posts to `localhost` | Every route except `GET /api/health` requires the `X-Echoes-Token` header; POST bodies must be `application/json`; the server sends no CORS headers and rejects `OPTIONS` |
| DNS rebinding | Requests whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>` are rejected |
| Another local user reads the token | The token is regenerated at every start and stored in `server.json` in your per-user config folder |
| You only want schema-driven builds | Run `echoes install --no-exec` (`"allow_exec": false`); `/api/exec` then answers 403. Exec is on only when the value is the JSON boolean `true` |
| A job wipes a design you were working on | The driver builds and clears only in documents it created. There is no override; a `force` key is rejected |
| A flood of requests stalls Fusion | Host and token are checked before a body is read. Limits: 8 MiB body, 15 s read timeout, 32 concurrent requests, 64 queued jobs |

The driver does **not** sandbox the Python it runs. Code sent to `/api/exec`, and the
code of every design family you load, runs with your user's full permissions. Only
load families you trust, exactly as you would with any Fusion add-in.

## Reporting a vulnerability

Open a private security advisory on the repository (Security → Advisories → Report a
vulnerability). Please do not open a public issue for an exploitable problem.
