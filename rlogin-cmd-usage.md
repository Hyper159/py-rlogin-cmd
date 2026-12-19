# rlogin-cmd.py 使用说明

## 简介

非交互式 rlogin 命令执行器。基于 BSD rlogin 协议（RFC 1282），自动登录远程服务器后执行指定命令，直接在当前控制台返回输出，不弹新窗口。

## 依赖

- Python 3.8+（CI 覆盖 3.10–3.12）
- 无第三方依赖（纯标准库）

## 用法

```
python rlogin-cmd.py [选项] 主机 命令
```

### 参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `-l 用户名` | 远程登录用户名 | 本地主机名 |
| `-i 用户名` | 本地用户名（握手用） | 本地主机名 |
| `-p 密码` | 登录密码（优先级最高） | 环境变量 `RLOGIN_PASS`，均未设置则为空 |
| `--port 端口` | rlogin 服务端口 | 513 |
| `-t 秒数` | 命令执行超时 | 15 |
| `主机` | 目标主机名或 IP | （必填） |
| `命令` | 要执行的远程命令 | （必填） |

### 示例

```powershell
# 基本用法
python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "whoami"

# 查看系统信息
python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "uname -a"

# 列出目录
python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "ls -la /opt/app"

# 执行多条命令
python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "hostname; pwd; whoami"

# 长时间命令需加大超时
python rlogin-cmd.py -l your_user -p your_password -t 60 192.0.2.10 "find / -name foo 2>/dev/null"

# 显示中文优化 (推荐)
$env:PYTHONIOENCODING='utf-8'; python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "ls /opt/app/*.docx"
```

### 用环境变量传密码（推荐）

`-p` 会留在 PowerShell 历史记录里。改用环境变量可避免密码出现在命令行中：

```powershell
$env:RLOGIN_PASS = 'your_password'
python rlogin-cmd.py -l your_user 192.0.2.10 "whoami"
```

若同时提供，`-p` 优先于 `RLOGIN_PASS`。

## 工作流程

1. 创建 socket，绑定保留端口（512-1023）
2. 连接远程 rlogin 服务（默认端口 513）
3. 发送 BSD rlogin 握手（用户名 + 终端类型）
4. 检测密码提示，自动注入密码
5. 等待 shell 提示符出现
6. 发送指定命令
7. 收集输出直到下一个提示符
8. 清理 ANSI 转义序列，去掉命令回显和提示符，返回纯文本

## 环境参数

运行时按实际情况替换，不要写死到脚本或文档里。

| 项目 | 值 |
|------|-----|
| 远程主机 | `192.0.2.10`（示例地址，替换为实际主机） |
| 用户名 | `your_user` |
| 密码 | 通过 `-p` 或环境变量 `RLOGIN_PASS` 传入 |
| 操作系统 | 远端 Unix/Linux（脚本不依赖具体发行版） |
| 默认目录 | 远端登录后的工作目录 |
| Shell 提示符 | 需以 `$`、`#` 或 `>` 结尾，供脚本识别 |

## 注意事项

- 命令用双引号包裹，避免 shell 解析特殊字符
- 每次调用建立新连接，命令之间不共享状态（工作目录、环境变量等不会保留）
- 超时默认 15 秒，长耗时命令用 `-t` 调大
- 密码建议通过环境变量 `RLOGIN_PASS` 传入，避免明文留在命令历史里；不要硬编码到脚本或提交到版本库
- 为正确显示中文，建议设置环境变量:
  - PowerShell: `$env:PYTHONIOENCODING='utf-8'`
  - CMD: `set PYTHONIOENCODING=utf-8`
