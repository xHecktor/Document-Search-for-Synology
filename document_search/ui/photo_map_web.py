"""Private loopback service and lazy Qt WebView2 host for the Photos map."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import secrets
from threading import Thread
from urllib.parse import urlsplit

ASSETS = Path(__file__).with_name('resources') / 'photo_map'
FILES = {
    'index.html': 'text/html; charset=utf-8',
    'map.js': 'text/javascript; charset=utf-8',
    'map.css': 'text/css; charset=utf-8',
    'leaflet.js': 'text/javascript; charset=utf-8',
    'leaflet.css': 'text/css; charset=utf-8',
}


class PhotoMapService:
    def __init__(self):
        self.capability = secrets.token_urlsafe(24)
        self.tiles = None
        self.thumbnail = None
        # Translated texts of the page as a script (``photo_map_texts.web_texts``); set in the GUI thread.
        self.texts = b'window.photoMapTexts = {};'
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                expected = f'127.0.0.1:{self.server.server_address[1]}'
                if self.headers.get('Host') != expected:
                    self.send_error(403)
                    return
                path = urlsplit(self.path).path
                prefix = '/' + service.capability + '/'
                if not path.startswith(prefix):
                    self.send_error(404)
                    return
                name = path[len(prefix):]
                content_type = FILES.get(name)
                data = None
                max_age = None
                if name == 'texts.js':
                    data = service.texts
                    content_type = 'text/javascript; charset=utf-8'
                elif content_type:
                    try:
                        data = (ASSETS / name).read_bytes()
                    except OSError:
                        self.send_error(404)
                        return
                elif (tiles := service.tiles) is not None and (match := re.fullmatch(r'tile/(\d{1,2})/(\d{1,8})/(\d{1,8})', name)):
                    data, max_age = tiles.get_cached(*map(int, match.groups()))
                    content_type = 'image/png'
                elif service.thumbnail is not None and (match := re.fullmatch(r'thumb/([a-f0-9]{24})', name)):
                    data = service.thumbnail(match[1])
                    content_type = 'image/png'
                if data is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(data)))
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Cache-Control', 'no-store' if max_age is None else f'private, max-age={max_age}')
                self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': .05},
                             name='photo-map', daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_address[1]}/{self.capability}/index.html'

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        if self.tiles is not None:
            self.tiles.close()


def initialize_webview():
    import os

    if os.name == 'nt':
        try:
            from PySide6.QtWebView import QtWebView
        except ImportError:
            return
        os.environ['QT_WEBVIEW_PLUGIN'] = 'webview2'
        QtWebView.initialize()
