import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from testing_agent_ai_worker.platform.http_client import (
    PlatformHttpClient,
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
