# rlogin-cmd

![CI](https://github.com/Hyper159/rlogin-cmd/actions/workflows/ci.yml/badge.svg)

A dependency-free Python CLI for the BSD `rlogin` protocol (RFC 1282): logs in,
runs one command non-interactively, and prints clean text back to your console.
Useful for legacy Unix hosts (AIX / HP-UX / Solaris) that only expose `rlogin`.

> **Security notice**
> `rlogin` sends credentials and session data **in plaintext** over TCP.
> `rlogin-cmd.py` also injects the password automatically. Use this tool
> **only** on hosts you are authorized to access, inside trusted networks.
> Prefer SSH whenever the target supports it. Never paste real hosts,
> credentials, or command output containing sensitive data into issues or PRs.

## 内容

| 文件 | 用途 |
|------|------|
| `rlogin-cmd.py` | 非交互式命令执行器：登录 → 执行一条命令 → 输出结果，适合脚本调用 |
| `rlogin.py` | 交互式终端客户端：本地做原始终端转发，适合手动排障 |
| `rlogin-cmd-usage.md` | 非交互版的详细参数、示例与工作流程说明 |

## 环境要求

- Python 3.8+（CI 覆盖 3.8–3.12）
- 无第三方运行时依赖（纯标准库）
- 目标主机开启 `rlogin` 服务（TCP 513）

## 快速开始

```powershell
# 密码通过环境变量传入（推荐，不会留在命令历史里）
$env:RLOGIN_PASS = 'your_password'
python rlogin-cmd.py -l your_user 192.0.2.10 "whoami"
```

```bash
export RLOGIN_PASS='your_password'
python rlogin-cmd.py -l your_user 192.0.2.10 "uname -a"
```

也可直接传参：

```powershell
python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "ls -la /opt/app"
```

中文输出乱码时设置 `PYTHONIOENCODING`：

```powershell
$env:PYTHONIOENCODING = 'utf-8'
```

## 交互式客户端

需要手动排障时，可使用直接复用当前终端的 `rlogin.py`：

```bash
python rlogin.py -l your_user 192.0.2.10
```

会话中按 `~.` 退出。注意：**`rlogin.py` 的 `-p` 参数表示端口，不是密码**；它的默认端口同样是 513。

## `rlogin-cmd.py` 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `-l 用户名` | 远程登录用户名 | 本地主机名 |
| `-i 用户名` | 本地用户名（握手用） | 本地主机名 |
| `-p 密码` | 登录密码（优先级高于环境变量） | 环境变量 `RLOGIN_PASS` |
| `--port 端口` | rlogin 服务端口 | 513 |
| `-t 秒数` | 命令执行超时 | 15 |
| `主机` | 目标主机名或 IP | 必填 |
| `命令` | 要执行的远程命令 | 必填 |

完整示例见 [rlogin-cmd-usage.md](rlogin-cmd-usage.md)。

## 工作原理

1. 创建 TCP 连接，并尝试绑定 512–1023 的保留源端口
2. 发送 BSD rlogin 握手：`\0` + 本地用户名 + 远程用户名 + `TERM=...`
3. 检测密码提示并自动注入密码
4. 等待 shell 提示符，发送命令，读取到下一个提示符为止
5. 剥离 ANSI 转义序列，去掉命令回显与提示符，返回纯文本

## 已知限制

- **协议不加密**：密码与输出全程明文，且密码可能出现在 `ps` 进程列表中
- **Linux 下需特权**：绑定 `<1024` 端口需要 root 或 `CAP_NET_BIND_SERVICE`，否则服务端可能拒绝连接；Windows 无此限制
- **提示符识别是启发式的**：以 `$`、`#` 或 `>` 结尾才判定为提示符，自定义 PS1 可能导致输出截断
- **不返回远端退出码**：单条命令失败时脚本无法自动判断，需要自行在命令里追加 `; echo $?`
- **每次调用新建连接**：命令之间不共享工作目录、环境变量等状态

## 测试与开发

纯标准库，无需安装依赖即可运行脚本。跑测试需要 `pytest`，代码风格检查使用 `ruff`：

```bash
pip install pytest ruff
pytest -v          # 运行全部测试（不需要真实服务器）
ruff check .       # 代码风格检查
```

`tests/` 覆盖字节解码、ANSI 清理、提示符识别和 rlogin 握手报文等纯逻辑，不依赖网络。CI 会在每次 push / PR 时自动执行。

## 贡献

欢迎提交 Issue 与 Pull Request。改动前请确认：

- 不引入第三方依赖
- 不提交任何真实主机、账号或密码
- 新增逻辑尽量保持可离线测试

## 许可证

[MIT](LICENSE)
