"""Isolated HTTPS ingress for the public PAC browser and transport tests."""
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ssl
from subprocess import run
from threading import Thread
from unittest.mock import patch


@contextmanager
def public_backend(app):
    from waitress import create_server

    def start(*args, **kwargs):
        return create_server(*args, **kwargs, asyncore_loop_timeout=.1)

    with patch("waitress.serve", side_effect=start):
        server = app.serve_public("127.0.0.1", 0)
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    try:
        yield int(server.effective_port)
    finally:
        server.task_dispatcher.shutdown()
        server.close()
        thread.join(5)


@contextmanager
def https_ingress(app, directory):
    cert, key = directory / "proxy.crt", directory / "proxy.key"
    run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-keyout",
         str(key), "-out", str(cert), "-subj", "/CN=127.0.0.1", "-addext",
         "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)

    with public_backend(app) as port:
        class Proxy(BaseHTTPRequestHandler):
            def relay(self):
                # Match Caddy's default trust policy: preserve Host and replace
                # client-supplied forwarding values at the TLS ingress.
                headers = {key: value for key, value in self.headers.items()
                           if key.lower() not in {"connection", "forwarded"} and not key.lower().startswith("x-forwarded-")}
                headers.update({"X-Forwarded-Proto": "https", "X-Forwarded-For": self.client_address[0],
                                "X-Forwarded-Host": self.headers["Host"], "Connection": "close"})
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                origin = HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    origin.request(self.command, self.path, body=body, headers=headers)
                    upstream = origin.getresponse()
                    self.send_response(upstream.status)
                    for name, value in upstream.getheaders():
                        if name.lower() not in {"connection", "transfer-encoding"}:
                            self.send_header(name, value)
                    self.end_headers()
                    self.wfile.write(upstream.read())
                finally:
                    origin.close()

            do_GET = do_POST = do_PATCH = relay

            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as server:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"https://127.0.0.1:{server.server_port}"
            finally:
                server.shutdown()
                thread.join(5)
