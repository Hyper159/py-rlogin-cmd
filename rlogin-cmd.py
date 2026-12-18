#!/usr/bin/env python3
"""
rlogin-cmd.py - 非交互式 rlogin 命令执行器
==========================================
基于 rlogin.py 的 socket 实现，自动登录后执行命令并返回输出。
不弹新窗口，完全在当前控制台完成。

用法:
    python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "whoami"
    python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "ls -la /opt/app"
    python rlogin-cmd.py -l your_user -p your_password -t 30 192.0.2.10 "find / -name foo 2>/dev/null"

    密码也可用环境变量 RLOGIN_PASS 传入，避免明文留在命令行历史中
    （-p 优先于环境变量）:
        $env:RLOGIN_PASS='your_password'
        python rlogin-cmd.py -l your_user 192.0.2.10 "whoami"

注意:
    为正确显示中文，建议设置环境变量:
        Windows PowerShell: $env:PYTHONIOENCODING='utf-8'
        CMD: set PYTHONIOENCODING=utf-8
"""

import argparse
import os
import socket
import sys
import time
import re
import struct


# ── 保留端口绑定 ──────────────────────────────────────────────────────

def _bind_reserved_port(sock):
    for port in range(1023, 511, -1):
        try:
            sock.bind(('0.0.0.0', port))
            return True
        except OSError:
            continue
    try:
        sock.bind(('0.0.0.0', 0))
        return True
    except OSError:
        return False


# ── rlogin 握手 ──────────────────────────────────────────────────────

def rlogin_handshake(sock, local_user, remote_user):
    sock.sendall(b'\x00')
    sock.sendall(local_user.encode() + b'\x00')
    sock.sendall(remote_user.encode() + b'\x00')
    sock.sendall(b'TERM=xterm-color/115200\x00')

    confirm = sock.recv(1)
    if not confirm:
        return -1, "服务端未响应握手"
    if confirm != b'\x00':
        msg = bytearray(confirm)
        while True:
            try:
                sock.settimeout(1.0)
                chunk = sock.recv(4096)
                if not chunk:
                    break
                msg.extend(chunk)
                if b'\n' in chunk or b'\r' in chunk:
                    break
            except socket.timeout:
                break
        sock.settimeout(None)
        return -1, msg.decode(errors='replace')
    return 0, ""


# ── 发送窗口大小 ──────────────────────────────────────────────────────

def _send_winsize(sock, rows=24, cols=80):
    pkt = b'\xff\xffss' + struct.pack('!HHHH', rows, cols, 0, 0)
    try:
        sock.sendall(pkt)
    except OSError:
        pass


# ── 远程字节解码 (UTF-8 为主，兼容 GBK 中文) ─────────────────────────

def _decode_remote(data: bytes) -> str:
    """
    解码远程服务器字节流，优先 UTF-8，失败部分尝试 GBK。
    适用于中文 AIX 系统输出。
    """
    if not data:
        return ""
    
    # 先尝试完整 UTF-8 解码 (AIX 中文系统常用)
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        pass
    
    # UTF-8 失败，尝试 GBK (另一种常见编码)
    try:
        return data.decode('gbk')
    except UnicodeDecodeError:
        pass
    
    # 都失败则用 latin-1 保底 (不会抛异常)
    return data.decode('latin-1', errors='replace')


# ── 清理 ANSI 转义序列和控制字符 ─────────────────────────────────────

def _strip_ansi(text):
    """移除 ANSI/VT 转义序列和控制字符，保留纯文本"""
    # CSI sequences
    text = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', text)
    # OSC sequences
    text = re.sub(r'\x1b\][^\x07]*\x07', '', text)
    text = re.sub(r'\x1b\][^\x1b]*\x1b\\\\', '', text)
    # Other escape
    text = re.sub(r'\x1b[^[\]]?', '', text)
    # Normalize line endings: \r\n → \n, standalone \r → \n
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    # Remove null bytes
    text = text.replace('\x00', '')
    return text


# ── 检测 shell 提示符 ────────────────────────────────────────────────

def _is_shell_prompt(text):
    """检测文本末尾是否是 shell 提示符 (hostname:path$ 或 user@host$ 等)"""
    stripped = text.strip()
    if not stripped:
        return False
    last_line = stripped.split('\n')[-1].strip()
    # KornShell / Bash 提示符: hostname:path$ 或 user@host:~$
    if re.search(r'\$\s*$', last_line):
        return True
    if last_line.endswith('# ') or last_line.endswith('#'):
        return True
    if last_line.endswith('> ') or last_line.endswith('>'):
        return True
    return False


# ── 非交互式命令执行 ─────────────────────────────────────────────────

def run_command(sock, password, command, timeout=15):
    """
    自动处理密码提示，等待 shell 就绪，执行命令，收集输出。
    返回 (success: bool, output: str)
    """
    # ── 阶段1: 等待密码提示并发送密码 ──
    sock.settimeout(1.0)
    buf = bytearray()
    deadline = time.time() + timeout

    while time.time() < deadline:
        try:
            data = sock.recv(65536)
            if not data:
                return False, "连接被关闭"
            buf.extend(data)
            if b'assword' in buf:
                break
        except socket.timeout:
            if buf and b'assword' not in buf:
                # 没有密码提示，可能不需要密码
                break
            continue
        except OSError as e:
            return False, f"读取错误: {e}"

    # 发送密码
    time.sleep(0.3)
    try:
        sock.sendall((password + '\r').encode())
    except OSError as e:
        return False, f"发送密码失败: {e}"

    # ── 阶段2: 等待 shell 提示符出现 ──
    sock.settimeout(2.0)
    buf2 = bytearray()
    deadline = time.time() + timeout

    while time.time() < deadline:
        try:
            data = sock.recv(65536)
            if not data:
                return False, "登录后连接被关闭"
            buf2.extend(data)
            text = _decode_remote(buf2)
            if _is_shell_prompt(text):
                break
        except socket.timeout:
            text = _decode_remote(buf2)
            if _is_shell_prompt(text):
                break
            # 如果已经读到不少数据但没提示符，再等几轮
            if len(buf2) > 500 and time.time() - deadline + timeout > 5:
                # 可能提示符已经在了但没被检测到，尝试发命令
                break
            continue
        except OSError as e:
            return False, f"等待 shell 错误: {e}"

    # ── 阶段3: 发送命令 ──
    time.sleep(0.2)
    try:
        sock.sendall((command + '\r').encode())
    except OSError as e:
        return False, f"发送命令失败: {e}"

    # ── 阶段4: 收集命令输出，等待下一个提示符 ──
    sock.settimeout(1.0)
    buf3 = bytearray()
    deadline = time.time() + timeout

    while time.time() < deadline:
        try:
            data = sock.recv(65536)
            if not data:
                break
            buf3.extend(data)
            text = _strip_ansi(_decode_remote(buf3))
            # 检测命令输出结束（下一个提示符出现）
            lines = text.strip().split('\n')
            if len(lines) > 1:
                last_line = lines[-1].strip()
                if re.search(r'\$\s*$', last_line) or last_line.endswith('#'):
                    # 再等一小会儿确保输出完整
                    time.sleep(0.2)
                    try:
                        extra = sock.recv(65536)
                        if extra:
                            buf3.extend(extra)
                    except socket.timeout:
                        pass
                    break
        except socket.timeout:
            # 超时可能是命令还在执行，继续等
            continue
        except OSError:
            break

    # ── 清理输出 ──
    raw = _decode_remote(buf3)
    cleaned = _strip_ansi(raw)

    # 去掉命令回显（第一行）和最后的提示符
    lines = cleaned.split('\n')
    # 去掉命令回显
    if lines and command in lines[0]:
        lines = lines[1:]
    elif len(lines) > 1 and command in lines[1]:
        lines = lines[2:]
    # 去掉最后的提示符
    while lines:
        last = lines[-1].strip()
        if (not last or
            re.search(r'\$\s*$', last) or
            last.endswith('#') or
            last.endswith('>')):
            lines = lines[:-1]
        else:
            break

    result = '\n'.join(lines).strip()
    return True, result


# ── 主入口 ───────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='非交互式 rlogin 命令执行器 - 自动登录并执行命令',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "whoami"
  python rlogin-cmd.py -l your_user -p your_password 192.0.2.10 "ls -la"
  python rlogin-cmd.py -l your_user -p your_password -t 30 192.0.2.10 "find / -name foo 2>/dev/null"
"""
    )
    parser.add_argument('-l', dest='remote_user', default=None,
                        help='远程用户名 (默认同本地)')
    parser.add_argument('-i', dest='local_user', default=None,
                        help='本地用户名 (默认系统当前用户)')
    parser.add_argument('-p', dest='password', default=None,
                        help='登录密码 (未指定时读取环境变量 RLOGIN_PASS)')
    parser.add_argument('--port', dest='port', type=int, default=513,
                        help='rlogin 服务端端口 (默认 513)')
    parser.add_argument('-t', dest='timeout', type=int, default=15,
                        help='命令执行超时秒数 (默认 15)')
    parser.add_argument('host', help='目标主机名或 IP')
    parser.add_argument('command', help='要执行的远程命令')

    args = parser.parse_args()

    local_user = args.local_user or socket.gethostname().split('.')[0]
    remote_user = args.remote_user or local_user
    password = args.password
    if password is None:
        password = os.environ.get('RLOGIN_PASS', "")

    # ── 创建 socket ──
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError as e:
        print(f"[错误] 创建 socket 失败: {e}", file=sys.stderr)
        return 1

    if not _bind_reserved_port(sock):
        print("[警告] 无法绑定保留端口", file=sys.stderr)

    # ── 连接 ──
    try:
        sock.connect((args.host, args.port))
    except OSError as e:
        print(f"[错误] 连接 {args.host}:{args.port} 失败: {e}", file=sys.stderr)
        sock.close()
        return 1

    # ── 握手 ──
    ret, err = rlogin_handshake(sock, local_user, remote_user)
    if ret != 0:
        print(f"[错误] 握手失败: {err}", file=sys.stderr)
        sock.close()
        return 1

    _send_winsize(sock, 24, 80)

    # ── 执行命令 ──
    success, output = run_command(sock, password, args.command, args.timeout)

    if success:
        # 安全输出：Windows 控制台 (GBK) 可能无法编码某些 Unicode 字符
        try:
            print(output)
        except UnicodeEncodeError:
            safe = output.encode(sys.stdout.encoding or 'utf-8',
                                 errors='replace').decode(sys.stdout.encoding or 'utf-8',
                                                           errors='replace')
            print(safe)
    else:
        try:
            print(f"[错误] {output}", file=sys.stderr)
        except UnicodeEncodeError:
            safe = output.encode(sys.stderr.encoding or 'utf-8',
                                 errors='replace').decode(sys.stderr.encoding or 'utf-8',
                                                           errors='replace')
            print(f"[错误] {safe}", file=sys.stderr)

    # ── 清理 ──
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()

    return 0 if success else 1


if __name__ == '__main__':
    sys.exit(main())
