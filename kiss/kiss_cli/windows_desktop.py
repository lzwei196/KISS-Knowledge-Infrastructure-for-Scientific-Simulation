"""Windows window host; the scientific service lives in an owned child process.

No browser profile, port, or process from the user's Chrome is reused. The
private stdin pipe controls shutdown; no HTTP shutdown endpoint is exposed.
"""
from __future__ import annotations

import html
import base64
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from urllib.parse import urlsplit


def _page(title: str, detail: str, *, loading: bool = False) -> str:
    ring = '<div class="ring"></div>' if loading else ''
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>
    body{{margin:0;background:#f7f8fa;color:#182331;font:16px/1.6 "Segoe UI",sans-serif;
    display:grid;place-items:center;height:100vh}}main{{max-width:660px;padding:36px}}
    h1{{font-size:26px}}p{{white-space:pre-wrap;overflow-wrap:anywhere;color:#506073}}
    .ring{{width:30px;height:30px;border:3px solid #dce5ed;border-top-color:#176b9a;
    border-radius:50%;animation:spin 1s linear infinite}}@keyframes spin{{to{{transform:rotate(360deg)}}}}
    </style></head><body><main>{ring}<h1>{html.escape(title)}</h1>
    <p>{html.escape(detail)}</p></main></body></html>'''


LOADING_HTML = _page('Starting GeoForge Desktop',
    'Loading your KI library. This can take a minute on the first launch.\n'
    'This window will open your workspace when it is ready.', loading=True)


def _local_url(value: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme == 'http' and url.hostname == '127.0.0.1'
                and url.username is None and url.password is None
                and url.port is not None and 0 < url.port < 65536
                and url.path == '/' and not url.query and not url.fragment)
    except (ValueError, TypeError):
        return False


class Backend:
    def __init__(self, state_dir: Path, models_dir: Path | None, workroot: Path | None):
        self._directory = tempfile.TemporaryDirectory(prefix='desktop-', dir=state_dir)
        self.status_path = Path(self._directory.name) / 'status.json'
        self.nonce = secrets.token_urlsafe(32)
        self.process = None
        self._job = None
        self._lock = threading.Lock()
        self._closed = False
        self._models = models_dir
        self._workroot = workroot

    def start(self) -> None:
        from .windows_desktop_native import BackendJob
        with self._lock:
            if self._closed:
                return
            command = [sys.executable]
            if not getattr(sys, 'frozen', False):
                command += ['-m', 'kiss_cli']
            if self._models is not None:
                command += ['--models', str(self._models)]
            command += ['_desktop-server', '--status', str(self.status_path), '--nonce', self.nonce]
            if self._workroot is not None:
                command += ['--workroot', str(self._workroot)]
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000))
            try:
                # The child waits for this handshake before loading KIs or
                # starting any workers, so it cannot outrun containment.
                self._job = BackendJob(self.process)
                self.process.stdin.write(b'start\n')
                self.process.stdin.flush()
            except BaseException:
                self.process.kill()
                self.process.wait(timeout=5)
                raise

    def status(self) -> dict:
        try:
            row = json.loads(self.status_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        if (not isinstance(row, dict) or type(row.get('protocol')) is not int
                or row.get('protocol') != 1 or type(row.get('pid')) is not int
                or row.get('nonce') != self.nonce or self.process is None
                or row.get('pid') != self.process.pid):
            return {}
        if row.get('state') == 'ready' and not _local_url(row.get('url')):
            raise RuntimeError('The local service returned an invalid address.')
        return row

    def stop(self, timeout: float = 8) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                if self.process is not None:
                    pipe = self.process.stdin
                    try:
                        if pipe is not None and not pipe.closed:
                            pipe.write(b'stop\n')
                            pipe.flush()
                    except (OSError, ValueError):
                        pass
                    finally:
                        if pipe is not None:
                            try:
                                pipe.close()
                            except OSError:
                                pass
                    try:
                        self.process.wait(timeout=timeout)
                    except subprocess.TimeoutExpired:
                        # Job close below also reaches grandchildren, even if
                        # their original parent has already exited.
                        pass
            finally:
                if self._job is not None:
                    self._job.close()
                if self.process is not None and self.process.poll() is None:
                    self.process.kill()
                    self.process.wait(timeout=5)
                self._directory.cleanup()


class Navigation:
    """The picker bridge belongs only to this launch's exact loopback origin."""
    def __init__(self, webview, window):
        self._webview = webview
        self._window = window
        self.url = None
        self._handlers = []
        self.failure = None
        self._host_pages = set()

    def allow_html(self, page: str) -> None:
        # WebView2 raises NavigationStarting with the encoded NavigateToString
        # content, then displays about:blank. Only our exact pages are trusted.
        self._host_pages.add('data:text/html;charset=utf-8;base64,' +
                             base64.b64encode(page.encode('utf-8')).decode('ascii'))

    def allowed(self, value: str) -> bool:
        if value == 'about:blank':
            return True  # only the host's loading/error NavigateToString page
        if value in self._host_pages:
            return True
        if not self.url:
            return False
        try:
            actual, expected = urlsplit(value), urlsplit(self.url)
            return (actual.scheme, actual.hostname, actual.port) == (
                expected.scheme, expected.hostname, expected.port
            ) and actual.username is None and actual.password is None
        except ValueError:
            return False

    def _open_link(self, value: str) -> None:
        try:
            target = urlsplit(value)
            if target.scheme not in {'https', 'http'} or not target.hostname:
                return
        except ValueError:
            return
        # Explicit links stay inside GeoForge, in a separate unprivileged view.
        self._webview.create_window('GeoForge — link', value, width=1000, height=750,
                                    min_size=(600, 400), js_api=None)

    def install(self) -> None:
        try:
            native = self._window.native
            control = native.webview

            def starting(_sender, args):
                uri = str(args.Uri)
                if not self.allowed(uri):
                    args.Cancel = True
                    if args.IsUserInitiated:
                        self._open_link(uri)

            def initialized(sender, args):
                if not args.IsSuccess:
                    self.failure = RuntimeError('The embedded browser could not start. '
                        'Repair or install Microsoft Edge WebView2 Runtime and try again.')
                    self._window.destroy()
                    return
                core = sender.CoreWebView2
                core.NewWindowRequested -= native.browser.on_new_window_request

                def new_window(_sender, request):
                    request.Handled = True
                    if request.IsUserInitiated:
                        self._open_link(str(request.Uri))

                core.NewWindowRequested += new_window
                self._handlers.append(new_window)

            control.NavigationStarting += starting
            control.CoreWebView2InitializationCompleted += initialized
            self._handlers.extend([starting, initialized])
        except Exception as error:
            self.failure = error
            # The supervisor must not navigate into the app without this gate.
            # destroy() here would wait for shown while before_show is running.


def run(models_dir: Path | None, workroot: Path | None) -> int:
    from . import app, firstrun
    from .windows_desktop_native import SingleInstance

    profile = firstrun.data_dir()
    profile.mkdir(parents=True, exist_ok=True)
    instance = SingleInstance(profile)
    backend = None
    worker = None
    closed = threading.Event()
    failed = threading.Event()
    try:
        if not instance.primary:
            instance.request_existing()
            return 0
        import webview
        webview.settings['SHOW_DEFAULT_MENUS'] = False
        webview.settings['ALLOW_FILE_URLS'] = False
        # WebView2 asks the user where to save each downloaded artifact.
        webview.settings['ALLOW_DOWNLOADS'] = True
        webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = False
        cache = profile / 'webview2'
        cache.mkdir(parents=True, exist_ok=True)
        backend = Backend(profile, models_dir, workroot)
        api = app._DesktopApi(webview)
        window = webview.create_window('GeoForge Desktop', html=LOADING_HTML,
            width=1200, height=800, min_size=(800, 560), background_color='#f7f8fa', js_api=api)
        api._window = window
        navigation = Navigation(webview, window)
        navigation.allow_html(LOADING_HTML)
        window.events.before_show += navigation.install
        window.events.closed += closed.set

        def report(error: Exception, details: str = '') -> None:
            from .ki_investigation import redact
            failed.set()
            backend.stop()
            if not closed.is_set():
                message = redact(str(error))[:1600]
                if details:
                    message += '\n\nError report: ' + details
                page = _page('GeoForge could not start', message +
                    '\n\nClose this window and try again. If it repeats, share the error report.')
                navigation.allow_html(page)
                window.load_html(page)
                while not closed.is_set():
                    if instance.wait_for_activation(0.1):
                        window.restore()
                        window.show()

        def supervise() -> None:
            try:
                if navigation.failure is not None:
                    raise navigation.failure
                backend.start()
                deadline = time.monotonic() + 180
                opened = False
                while not closed.is_set():
                    if not opened and time.monotonic() > deadline:
                        raise TimeoutError('Loading the local KI library took too long.')
                    if instance.wait_for_activation(0.1):
                        window.restore()
                        window.show()
                    row = backend.status()
                    if row.get('state') == 'failed':
                        report(RuntimeError(row.get('error', 'The local service could not start.')),
                               row.get('report_path', ''))
                        return
                    if backend.process.poll() is not None:
                        raise RuntimeError('The local GeoForge service stopped unexpectedly. '
                                           'Close this window and start GeoForge again.')
                    if not opened and row.get('state') == 'ready':
                        url = row['url']
                        # The status is published immediately after bind. Check
                        # an actual response before replacing the loading page.
                        try:
                            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                            with opener.open(url + 'api/runtime/identity', timeout=2) as response:
                                if response.status != 200:
                                    continue
                        except OSError:
                            continue
                        navigation.url = url
                        window.load_url(url)
                        opened = True
            except Exception as error:
                if not closed.is_set():
                    path = ''
                    try:
                        from .ki_investigation import redact
                        path = app._write_windows_startup_report(redact(str(error)))
                    except Exception:
                        pass
                    try:
                        report(error, str(path))
                    except Exception:
                        failed.set()
                        navigation.failure = error
                        window.destroy()

        def started():
            nonlocal worker
            worker = threading.Thread(target=supervise, daemon=True, name='geoforge-desktop')
            worker.start()

        def close_windows():
            closed.set()
            for child in list(webview.windows):
                if child is not window:
                    child.destroy()

        window.events.closing += close_windows

        webview.start(started, gui='edgechromium', private_mode=False, storage_path=str(cache))
        if navigation.failure is not None:
            raise navigation.failure
        return 1 if failed.is_set() else 0
    finally:
        closed.set()
        if worker is not None:
            worker.join(timeout=3)
        if backend is not None:
            backend.stop()
        instance.close()
