# rlogin-cmd

![CI](https://github.com/Hyper159/py-rlogin/actions/workflows/ci.yml/badge.svg)

[中文](README.md) | English

A dependency-free Python CLI for the BSD `rlogin` protocol (RFC 1282): a non-interactive command runner built for scripts and automation. It logs in to a remote host, runs one command, and returns cleaned plain-text output. Useful for legacy Unix hosts (AIX / HP-UX / Solaris) that only expose `rlogin`. **AI agents can use it directly as a remote execution tool.**

> **Security notice**
> `rlogin` sends credentials and session data **in plaintext** over TCP.
> `rlogin-cmd.py` also injects the password automatically. Use this tool
> **only** on hosts you are authorized to access, inside trusted networks.
> Prefer SSH whenever the target supports it. Never paste real hosts,
> credentials, or command output containing sensitive data into issues or PRs.

## Contents

| File | Purpose |
|------|---------|
| `rlogin-cmd.py` | Non-interactive command runner: login → run one command → print output; suitable for scripts |
| `rlogin.py` | Interactive terminal client: forwards the local raw terminal; suitable for manual troubleshooting |
| `rlogin-cmd-usage.md` | Detailed options, examples, and workflow for the non-interactive runner (written in Chinese) |

## Requirements

- Python 3.8+ (CI covers 3.10–3.12)
- No third-party runtime dependencies (standard library only)
- Target host has the `rlogin` service enabled (TCP 513)

## Quick Start

```powershell
# Pass the password via an environment variable (recommended; keeps it out of command history)
$env:RLOGIN_PASS = 'your_password'
python rlogin-cmd.py -l your_user 192.0.2.10 "whoami"
```

```bash
export RLOGIN_PASS='your_password'
python rlogin-cmd.py -l your_user 192.0.2.10 "uname -a"
```

You can also pass it directly:

```powershell
python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "ls -la /opt/app"
```

If non-ASCII output is garbled, set `PYTHONIOENCODING`:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
```

## Interactive Client

For manual troubleshooting, use `rlogin.py`, which reuses the current terminal:

```bash
python rlogin.py -l your_user 192.0.2.10
```

Press `~.` to exit the session. Note: **`-p` in `rlogin.py` means port, not password**; its default port is also 513.

## `rlogin-cmd.py` Options

| Option | Description | Default |
|--------|-------------|---------|
| `-l USER` | Remote login user | Local hostname |
| `-i USER` | Local user (for handshake) | Local hostname |
| `-p PASSWORD` | Login password (takes precedence over the environment variable) | Environment variable `RLOGIN_PASS` |
| `--port PORT` | rlogin service port | 513 |
| `-t SECONDS` | Command execution timeout | 15 |
| `HOST` | Target hostname or IP | Required |
| `COMMAND` | Remote command to execute | Required |

See [rlogin-cmd-usage.md](rlogin-cmd-usage.md) for full examples (in Chinese).

## How It Works

1. Creates a socket, tries to bind a reserved source port in 512–1023, then connects to the remote rlogin service
2. Sends the BSD rlogin handshake: `\0` + local user + remote user + `TERM=...`
3. Detects the password prompt and injects the password automatically
4. Waits for the shell prompt, sends the command, and reads until the next prompt
5. Strips ANSI escape sequences, removes the command echo and prompt, and returns plain text

## Known Limitations

- **Unencrypted protocol**: the password and output are sent in plaintext, and the password may appear in the `ps` process list
- **Requires privileges on Linux**: binding ports `<1024` requires root or `CAP_NET_BIND_SERVICE`, otherwise the server may reject the connection; Windows has no such restriction
- **Heuristic prompt detection**: during login, lines ending in `$`, `#`, or `>` are treated as prompts; when collecting command output, only lines ending in `$` or `#` are treated as the end. A custom PS1 may truncate output
- **No remote exit code**: scripts cannot automatically detect when a single command fails; append `; echo $?` to the command yourself
- **New connection per invocation**: state such as working directory and environment variables is not shared between calls

## Testing and Development

Standard library only; no dependencies are needed to run the scripts. Running tests requires `pytest`, and linting uses `ruff`:

```bash
pip install pytest ruff
pytest -v          # run all tests (no real server needed)
ruff check .       # lint check
```

`tests/` covers pure logic such as byte decoding, ANSI cleaning, prompt detection, and rlogin handshake packets, without network access. CI runs automatically on every push / PR.

## Contributing

Issues and Pull Requests are welcome. Before submitting, please confirm:

- No third-party dependencies are introduced
- No real hosts, accounts, or passwords are committed
- New logic is kept testable offline where possible

## License

[MIT](LICENSE)