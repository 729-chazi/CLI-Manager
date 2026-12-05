#!/usr/bin/env python3
"""
netproxy — 直连代理，绕过被劫持的 fake-IP DNS。

背景
----
在部分 VPN（TUN 模式）环境下，系统 DNS 会把 registry.npmjs.org / github.com 等
域名解析到 198.18.x.x 的保留假 IP，导致包管理器直连失败（ECONNREFUSED）。

做法
----
把域名用 DNS-over-HTTPS 解析成真实公网 IP，再直接连接该 IP：
  * DNS 查询直连 1.1.1.1 / 8.8.8.8（用 IP 直连，不经过被劫持的系统 DNS）
  * 数据流走本机常规网络
  * 不修改任何系统代理 / PAC / DNS / 路由设置
  * 仅通过子进程环境变量临时生效，不影响系统其他软件的网络路径

用法
----
    HTTPS_PROXY=http://127.0.0.1:18099 npm install -g vercel@latest

或作为模块：

    from netproxy import DirectProxy
    proxy = DirectProxy()
    proxy.start()
    env = {"HTTPS_PROXY": proxy.url}
"""
import http.server
import json
import socket
import socketserver
import ssl
import sys
import threading
import time
import urllib.parse
import urllib.request

# (resolver IP, DoH hostname, path prefix) —— 直接用 IP 连，绕开系统 DNS
DOH_RESOLVERS = (
    ("1.1.1.1", "cloudflare-dns.com", "/dns-query"),
    ("1.0.0.1", "cloudflare-dns.com", "/dns-query"),
    ("8.8.8.8", "dns.google", "/resolve"),
)

_ipv4_re = __import__("re").compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def _doh_query(name):
    """Resolve a hostname to real public IPv4 addresses over DoH."""
    quoted = urllib.parse.quote(name)
    last_error = None
    for resolver_ip, doh_host, path_prefix in DOH_RESOLVERS:
        try:
            raw = socket.create_connection((resolver_ip, 443), timeout=12)
        except OSError as exc:
            last_error = exc
            continue
        try:
            ctx = ssl.create_default_context()
            tls = ctx.wrap_socket(raw, server_hostname=doh_host)
            request = (
                "GET %s?name=%s&type=A HTTP/1.1\r\n"
                "Host: %s\r\n"
                "Accept: application/dns-json\r\n"
                "User-Agent: cli-manager\r\n"
                "Connection: close\r\n\r\n"
            ) % (path_prefix, quoted, doh_host)
            tls.sendall(request.encode())
            chunks = []
            while True:
                chunk = tls.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
            tls.close()
            raw_bytes = b"".join(chunks)
            head, _, body = raw_bytes.partition(b"\r\n\r\n")
            if b"transfer-encoding: chunked" in head.lower():
                body = _dechunk(body)
            data = json.loads(body.decode("utf-8", "replace"))
            ips = [
                answer["data"]
                for answer in data.get("Answer", [])
                if answer.get("type") == 1 and _ipv4_re.match(answer.get("data", ""))
            ]
            if ips:
                return ips
        except Exception as exc:  # noqa: BLE001 - resolver fallback
            last_error = exc
    raise OSError("DoH resolution failed for %s: %s" % (name, last_error))


def _dechunk(body):
    """Decode an HTTP/1.1 chunked body. Bytes in, bytes out.

    Mixing str and bytes here silently killed the 8.8.8.8 DoH fallback, which
    answers with Transfer-Encoding: chunked.
    """
    out = []
    while body:
        line, _, body = body.partition(b"\r\n")
        try:
            size = int(line.split(b";")[0].strip(), 16)
        except ValueError:
            break
        if size == 0:
            break
        out.append(body[:size])
        body = body[size + 2:]
    return b"".join(out)


class _Resolver:
    """Cached DoH resolver, thread safe, bounded, with TTL."""

    MAX_ENTRIES = 256
    TTL_SECONDS = 300.0

    def __init__(self):
        self._cache = {}
        self._lock = threading.Lock()

    def resolve(self, host):
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(host)
            if hit and (now - hit[1]) < self.TTL_SECONDS:
                return hit[0]
        ips = _doh_query(host)
        done_at = time.monotonic()
        with self._lock:
            if len(self._cache) >= self.MAX_ENTRIES:
                expired = [k for k, v in self._cache.items()
                           if (done_at - v[1]) >= self.TTL_SECONDS]
                for k in expired:
                    self._cache.pop(k, None)
                if len(self._cache) >= self.MAX_ENTRIES:
                    self._cache.clear()
            self._cache[host] = (ips, done_at)
        return ips


_resolver = _Resolver()


def resolve(host):
    return _resolver.resolve(host)


def connect_direct(host, port, timeout=30):
    """Open a socket to the real upstream, bypassing fake-IP DNS."""
    if _ipv4_re.match(host):
        # already an address — a resolver would only get in the way
        return socket.create_connection((host, port), timeout=timeout)
    last = None
    for ip in resolve(host):
        try:
            return socket.create_connection((ip, port), timeout=timeout)
        except OSError as exc:
            last = exc
    raise last if last else OSError("cannot connect to %s:%d" % (host, port))


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "cli-manager-netproxy"

    def log_message(self, fmt, *args):
        if self.server.verbose:
            sys.stderr.write("[netproxy] %s %s\n" % (self.address_string(), fmt % args))

    def do_CONNECT(self):
        host, _, port = self.path.partition(":")
        try:
            port = int(port or 443)
        except ValueError:
            self.send_error(400, "bad port")
            return
        try:
            upstream = connect_direct(host, port)
        except Exception as exc:  # noqa: BLE001
            self.send_error(502, "connect failed: %s" % exc)
            return
        self.send_response(200, "Connection Established")
        self.end_headers()
        self._pipe(self.connection, upstream)

    def _pipe(self, client, upstream):
        def forward(src, dst):
            try:
                while True:
                    chunk = src.recv(65536)
                    if not chunk:
                        break
                    dst.sendall(chunk)
            except OSError:
                pass
            finally:
                for sock in (src, dst):
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    try:
                        sock.close()
                    except OSError:
                        pass

        worker = threading.Thread(target=forward, args=(client, upstream), daemon=True)
        worker.start()
        forward(upstream, client)
        worker.join(timeout=5)

    def do_GET(self):
        # Plain HTTP (absolute-form) proxying. The request must go to the
        # DoH-resolved address: building a urllib opener here would fall back
        # to the hijacked system resolver and land on a fake 198.18.x.x IP.
        parsed = urllib.parse.urlparse(self.path)
        host = parsed.hostname
        if not host:
            self.send_error(400, "bad request")
            return
        port = parsed.port or 80
        try:
            upstream = connect_direct(host, port)
        except Exception as exc:  # noqa: BLE001
            self.send_error(502, "connect failed: %s" % exc)
            return

        path = urllib.parse.urlunparse(
            ("", "", parsed.path or "/", parsed.params, parsed.query, "")
        )
        # forward the client's own headers (Accept, Authorization, …)
        forwarded = []
        seen_headers = set()
        for key, value in self.headers.items():
            lowered = key.lower()
            if lowered in ("host", "connection", "proxy-connection",
                           "content-length", "transfer-encoding"):
                continue
            seen_headers.add(lowered)
            forwarded.append("%s: %s\r\n" % (key, value))
        if "user-agent" not in seen_headers:
            forwarded.append("User-Agent: cli-manager/1.0\r\n")
        if "accept" not in seen_headers:
            forwarded.append("Accept: */*\r\n")
        request = (
            "GET %s HTTP/1.1\r\n"
            "Host: %s\r\n"
            "%s"
            "Connection: close\r\n\r\n"
        ) % (path, parsed.netloc, "".join(forwarded))
        try:
            upstream.sendall(request.encode())
            chunks = []
            while True:
                chunk = upstream.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
            raw = b"".join(chunks)
        except OSError as exc:
            try:
                upstream.close()
            except OSError:
                pass
            self.send_error(502, "request failed: %s" % exc)
            return
        try:
            upstream.close()
        except OSError:
            pass

        head, _, body = raw.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        status_line = lines[0] if lines else b"HTTP/1.1 502 Bad Gateway"
        try:
            status = int(status_line.split()[1])
        except (IndexError, ValueError):
            status = 502
        chunked = any(
            line.lower().startswith(b"transfer-encoding:") and b"chunked" in line.lower()
            for line in lines[1:]
        )
        if chunked:
            # the body is still chunk-framed; unwrap it before re-framing with
            # a Content-Length, or the client gets garbage
            body = _dechunk(body)
        self.send_response(status)
        for line in lines[1:]:
            name, _, value = line.partition(b":")
            key = name.decode("latin-1").strip()
            if key.lower() in ("transfer-encoding", "connection", "content-length",
                               "proxy-connection", "server", "date"):
                continue
            self.send_header(key, value.decode("latin-1").strip())
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    verbose = False


class DirectProxy:
    """An HTTP CONNECT proxy that connects straight to real upstream IPs."""

    def __init__(self, host="127.0.0.1", port=0, verbose=False):
        self.host = host
        self.port = port
        self.verbose = verbose
        self._server = None
        self._thread = None

    def start(self):
        if self._server is not None:
            return self
        server = _Server((self.host, self.port), _Handler)
        server.verbose = self.verbose
        self._server = server
        self.port = server.server_address[1]
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    @property
    def url(self):
        return "http://%s:%d" % (self.host, self.port)

    def probe(self, host="registry.npmjs.org"):
        """Resolve a host through DoH to prove the direct path works."""
        try:
            ips = resolve(host)
            return {"ok": bool(ips), "host": host, "ips": ips[:3]}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "host": host, "error": str(exc)}

    def env(self):
        """Environment overrides that route a subprocess through this proxy."""
        overrides = {
            "HTTPS_PROXY": self.url,
            "HTTP_PROXY": self.url,
            "https_proxy": self.url,
            "http_proxy": self.url,
            "npm_config_https_proxy": self.url,
            "npm_config_proxy": self.url,
        }
        # anything inherited that would send traffic somewhere else is dropped
        overrides["NO_PROXY"] = "localhost,127.0.0.1,::1"
        overrides["no_proxy"] = overrides["NO_PROXY"]
        return overrides


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 18099
    verbose = "-v" in sys.argv
    proxy = DirectProxy(port=port, verbose=verbose)
    proxy.start()
    sys.stderr.write("[netproxy] listening on %s (direct egress, fake-IP bypass)\n" % proxy.url)
    sys.stderr.flush()
    try:
        while True:
            threading.Event().wait(3600)
    except KeyboardInterrupt:
        proxy.stop()


if __name__ == "__main__":
    main()
