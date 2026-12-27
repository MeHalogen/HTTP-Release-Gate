"""Isolated HTTP fixture for exercising release artifacts on a CI runner."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import time


class Products(BaseHTTPRequestHandler):
    calls = 0

    def do_GET(self):
        path = self.path.partition("?")[0]
        body = b'{"products":[]}'
        if path == "/ready":
            body = b"ok"
        elif path == "/version":
            body = b'{"version":2}'
        elif path == "/login":
            body = b"<html>Sign in</html>"
        elif path not in {"/work", "/slow"}:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if path == "/slow":
            Products.calls += 1
            if Products.calls % 20 in {6, 17}:
                time.sleep(0.4)
        self.wfile.write(body)


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 18887), Products) as server:
        server.serve_forever()
