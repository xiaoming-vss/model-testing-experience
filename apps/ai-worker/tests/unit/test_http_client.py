import asyncio
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from httpcore._backends.auto import AutoBackend

from testing_agent_ai_worker.platform import http_client
from testing_agent_ai_worker.platform.http_client import (
    PlatformHttpClient,
    RequestStartExpired,
    lease_rejected,
)


class PlatformHttpClientTests(unittest.TestCase):
    def test_headers_use_x_worker_token_name(self) -> None:
        client = PlatformHttpClient(
            base_url="https://platform.example.com",
            worker_token="worker-secret",
        )

        headers = client._headers()

        self.assertEqual(headers["X-Worker-Token"], "worker-secret")
        self.assertNotIn("X-Worker-Key", headers)


def _status_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request(
        "PATCH", "https://platform.example.com/internal/ai-worker/tasks/t/progress"
    )
    return httpx.HTTPStatusError(
        "rejected", request=request, response=httpx.Response(status, request=request)
    )


class LeaseRejectionTests(unittest.TestCase):
    def test_only_a_lost_lease_is_a_rejection(self) -> None:
        # The control plane uses these when the execution is no longer this worker's.
        for status in (401, 403, 404, 409, 410):
            self.assertTrue(lease_rejected(_status_error(status)), status)
        # A wrong request, throttling or an outage says nothing about the lease.
        for status in (400, 422, 429, 500, 503):
            self.assertFalse(lease_rejected(_status_error(status)), status)

        self.assertFalse(lease_rejected(httpx.ConnectError("unreachable")))
        self.assertFalse(lease_rejected(RuntimeError("not an HTTP failure")))


class RequestTimeoutTests(unittest.TestCase):
    def test_renewal_deadline_cancels_a_trickling_response(self) -> None:
        disconnected = threading.Event()
        began = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Length", "100")
                self.end_headers()
                began.set()
                try:
                    for byte in b"{}" + b" " * 98:
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                        threading.Event().wait(0.025)
                except (BrokenPipeError, ConnectionResetError):
                    disconnected.set()

            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = PlatformHttpClient(base_url=f"http://127.0.0.1:{server.server_port}")
                with self.assertRaises(httpx.TimeoutException):
                    client.post("/started", {}, timeout_seconds=0.5)
                self.assertTrue(began.is_set())
                self.assertTrue(disconnected.wait(1))
            finally:
                server.shutdown()
                thread.join()

    def test_a_callers_bound_can_only_shorten_the_configured_timeout(self) -> None:
        client = PlatformHttpClient(base_url="https://platform.example.com", timeout_seconds=60)

        self.assertEqual(60, client._timeout(None))
        self.assertEqual(15, client._timeout(15))
        self.assertEqual(60, client._timeout(120))
        self.assertEqual(0.025, client._timeout(0.025))

    def test_expired_absolute_deadline_prevents_sending(self) -> None:
        client = PlatformHttpClient(base_url="https://platform.invalid")
        with unittest.mock.patch.object(httpx, "AsyncClient") as transport:
            with self.assertRaises(httpx.TimeoutException):
                client.patch("/progress", {}, deadline_monotonic=time.monotonic() - 1)
            transport.assert_not_called()

    def test_completion_queued_until_lease_expiry_performs_no_post(self) -> None:
        loop = http_client._http_loop()
        release = threading.Event()
        queued = threading.Event()
        original_schedule = asyncio.run_coroutine_threadsafe

        def schedule(coro, event_loop):
            future = original_schedule(coro, event_loop)
            queued.set()
            return future

        def submit():
            try:
                client.post("/completed", {}, start_before_monotonic=101)
            except Exception as exc:
                failures.append(exc)

        failures = []
        client = PlatformHttpClient(base_url="https://platform.invalid")
        transport = unittest.mock.MagicMock()
        transport.__aenter__.return_value = transport
        transport.send = unittest.mock.AsyncMock()
        with (
            unittest.mock.patch.object(http_client, "time") as clock,
            unittest.mock.patch.object(httpx, "AsyncClient", return_value=transport),
            unittest.mock.patch.object(asyncio, "run_coroutine_threadsafe", side_effect=schedule),
        ):
            clock.monotonic.return_value = 100
            loop.call_soon_threadsafe(release.wait, 5)
            thread = threading.Thread(target=submit)
            thread.start()
            try:
                self.assertTrue(queued.wait(3))
                clock.monotonic.return_value = 102
            finally:
                release.set()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(failures), 1)
        self.assertIsInstance(failures[0], RequestStartExpired)
        transport.build_request.assert_called_once_with("POST", "/completed", json={})
        transport.send.assert_not_awaited()

    def test_completion_crossing_start_cutoff_finishes_with_configured_budget(self):
        client = PlatformHttpClient(base_url="https://platform.invalid", timeout_seconds=10)
        transport = unittest.mock.MagicMock()
        transport.__aenter__.return_value = transport

        async def send(_request):
            clock.monotonic.return_value = 102
            return httpx.Response(
                200,
                json={"status": "success"},
                request=httpx.Request("POST", "https://platform.invalid/completed"),
            )

        transport.send = unittest.mock.AsyncMock(side_effect=send)
        with (
            unittest.mock.patch.object(http_client, "time") as clock,
            unittest.mock.patch.object(httpx, "AsyncClient", return_value=transport) as factory,
        ):
            clock.monotonic.return_value = 100
            result = client.post("/completed", {}, start_before_monotonic=101)
        self.assertEqual(result, {"status": "success"})
        self.assertEqual(factory.call_args.kwargs["timeout"], 10)

    def test_completion_preparation_crossing_cutoff_does_not_send(self):
        client = PlatformHttpClient(base_url="https://platform.invalid")
        transport = unittest.mock.MagicMock()
        transport.__aenter__.return_value = transport
        transport.send = unittest.mock.AsyncMock()

        def build_request(*_args, **_kwargs):
            clock.monotonic.return_value = 102
            return httpx.Request("POST", "https://platform.invalid/completed")

        transport.build_request.side_effect = build_request
        with (
            unittest.mock.patch.object(http_client, "time") as clock,
            unittest.mock.patch.object(httpx, "AsyncClient", return_value=transport),
        ):
            clock.monotonic.return_value = 100
            with self.assertRaises(RequestStartExpired):
                client.post("/completed", {}, start_before_monotonic=101)
        transport.send.assert_not_awaited()

    def test_real_connection_crossing_cutoff_sends_no_post(self):
        clock = unittest.mock.Mock()
        clock.monotonic.return_value = 100
        original_connect = AutoBackend.connect_tcp
        connected = threading.Event()
        posts = []

        async def connect(*args, **kwargs):
            stream = await original_connect(*args, **kwargs)
            await asyncio.sleep(0.05)
            clock.monotonic.return_value = 102
            connected.set()
            return stream

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                posts.append(self.path)
                self.send_response(204)
                self.end_headers()

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = PlatformHttpClient(base_url=f"http://127.0.0.1:{server.server_port}")
                with (
                    unittest.mock.patch.object(http_client, "time", clock),
                    unittest.mock.patch.object(AutoBackend, "connect_tcp", connect),
                    self.assertRaises(RequestStartExpired) as failed,
                ):
                    client.post("/completed", {}, start_before_monotonic=101)
            finally:
                server.shutdown()
                thread.join()
        self.assertTrue(connected.is_set())
        self.assertFalse(lease_rejected(failed.exception))
        self.assertEqual(posts, [])

    def test_real_response_crossing_cutoff_finishes_after_post_started(self):
        clock = unittest.mock.Mock()
        clock.monotonic.return_value = 100
        posts = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                posts.append(self.path)
                clock.monotonic.return_value = 102
                time.sleep(0.08)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = PlatformHttpClient(
                    base_url=f"http://127.0.0.1:{server.server_port}", timeout_seconds=10
                )
                with unittest.mock.patch.object(http_client, "time", clock):
                    result = client.post("/completed", {}, start_before_monotonic=101)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(result, {})
        self.assertEqual(posts, ["/completed"])

    def test_header_guard_runs_on_reused_http11_connection(self):
        peers = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                peers.append(self.client_address)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_args):
                pass

        async def send(base_url):
            async with httpx.AsyncClient(base_url=base_url) as client:
                for _ in range(2):
                    response = await client.post(
                        "/completed",
                        json={},
                        extensions={
                            "trace": http_client._completion_trace(time.monotonic() + 5, "POST")
                        },
                    )
                    self.assertEqual(response.status_code, 200)
                with self.assertRaises(RequestStartExpired):
                    await client.post(
                        "/completed",
                        json={},
                        extensions={
                            "trace": http_client._completion_trace(time.monotonic() - 1, "POST")
                        },
                    )

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                asyncio.run(send(f"http://127.0.0.1:{server.server_port}"))
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(len(peers), 2)
        self.assertEqual(peers[0], peers[1])

    def test_every_json_call_sends_its_timeout_to_httpx(self) -> None:
        client = PlatformHttpClient(base_url="https://platform.example.com", timeout_seconds=60)
        context = unittest.mock.MagicMock()
        context.__enter__.return_value = context
        async_context = unittest.mock.MagicMock()
        async_context.__aenter__.return_value = async_context
        async_context.request = unittest.mock.AsyncMock(return_value=context)
        with (
            unittest.mock.patch.object(httpx, "Client", return_value=context) as factory,
            unittest.mock.patch.object(httpx, "AsyncClient", return_value=async_context) as writes,
        ):
            client.post("/p", json_body={}, timeout_seconds=15)
            client.get("/g", timeout_seconds=5)
            client.patch("/h", json_body={})

        self.assertEqual(
            [5],
            [call.kwargs["timeout"] for call in factory.call_args_list],
        )
        for call, limit in zip(writes.call_args_list, (15, 60), strict=True):
            self.assertGreater(call.kwargs["timeout"], 0)
            self.assertLessEqual(call.kwargs["timeout"], limit)


if __name__ == "__main__":
    unittest.main()
