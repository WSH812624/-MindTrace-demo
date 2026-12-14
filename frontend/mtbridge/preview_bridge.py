"""Local development bridge. Credentials are supplied by the local Node process."""
import os
import json
from http.server import ThreadingHTTPServer
import bridge

class Handler(bridge.Handler):
    def do_POST(self):
        if self.headers.get("X-Local-Token") != os.environ["MT_LOCAL_TOKEN"]:
            return self._json(403, {"ok": False})
        if self.path == "/settings":
            length = int(self.headers.get("Content-Length") or 0)
            if length > 12000:
                return self._json(413, {"ok":False})
            body = json.loads(self.rfile.read(length))
            os.environ["MT_API_KEY"] = body.get("key", "")
            os.environ["MT_URL"] = body["url"]
            os.environ["MT_MODEL"] = body["model"]
            bridge.BRIDGE = bridge.Bridge("live")
            return self._json(200, {"ok":True})
        return super().do_POST()

ThreadingHTTPServer(("127.0.0.1", 8171), Handler).serve_forever()
