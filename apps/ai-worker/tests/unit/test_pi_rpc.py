"""Exercise real subprocess pipes against a deterministic Pi protocol peer."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from testing_agent_ai_worker.agent.pi import Pi, check_runtime
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.core.children import ChildRegistry, children
from testing_agent_ai_worker.core.errors import AgentOutputError

PEER = r"""#!/usr/bin/env python3
import json,sys,time,os
from pathlib import Path
if '--version' in sys.argv:
 print('1.3.0');sys.exit()
Path('pid').write_text(str(os.getpid()))
line=sys.stdin.buffer.readline()
r=json.loads(line)
m=r['message']
def emit(x):
 print(json.dumps(x),flush=True)
if m=='crash':sys.exit(2)
if m=='invalid':print('not json',flush=True);time.sleep(60)
if m=='timeout':time.sleep(60)
if m=='reject':
 emit({'type':'response','id':r['id'],'success':False,'error':'SECRET'});time.sleep(60)
response={'type':'response','id':r['id'],'success':True,'data':{'disposition':'handled' if m=='handled' else 'started'}}
if m=='bad_ack':response['success']='false'
if m=='bad_record':emit(None)
if m!='fast':emit(response)
if m=='handled':time.sleep(60)
session=Path(sys.argv[sys.argv.index('--session')+1])
history=json.loads(session.read_text()) if session.exists() else []
history.append(m);session.write_text(json.dumps(history))
if m=='recover':
 emit({'type':'message_end','message':{'role':'assistant','stopReason':'error','errorMessage':'SECRET'}})
 emit({'type':'agent_end'})
content=json.dumps({'history':history,'images':r.get('images',[]),'agentDir':os.environ['PI_CODING_AGENT_DIR'],'hasKey':bool(os.environ.get('MTX_PI_API_KEY')),'argv':sys.argv,'env':dict(os.environ)})
emit({'type':'message_end','message':{'role':'assistant','stopReason':m if m in ('length','error','aborted') else 'stop','content':[{'type':'text','text':content}],'usage':{'input':3,'output':2}}})
emit({'type':'agent_end'})
emit({'type':'agent_settled'})
if m=='fast':emit(response)
for _ in sys.stdin:pass
"""


class PiRpcTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        peer = self.root / "pi"
        peer.write_text(PEER)
        peer.chmod(0o755)
        self.config = {
            **PiConfig(
                executable=str(peer), runtime_root=str(self.root), stream_idle_timeout_seconds=0.3
            ).model_dump(),
            "model": "m",
            "base_url": "https://example.test/v1",
            "api_key": "secret",
        }
        self.path = self.root / "config.json"
        self.save()
        self.workspace = self.root / "work"

    def save(self):
        self.path.write_text(json.dumps(self.config))

    def client(self):
        return Pi.from_config(config_path=str(self.path), workspace=str(self.workspace))

    async def test_images_session_resume_and_temporary_configuration_cleanup(self):
        image = self.root / "image.png"
        image.write_bytes(b"image")
        async with self.client() as bot:
            first = await bot.run("hello\u2028world", session_key="run", media=[str(image)])
        data = json.loads(first.content)
        self.assertEqual(data["images"][0]["mimeType"], "image/png")
        self.assertEqual(data["images"][0]["data"], "aW1hZ2U=")
        self.assertTrue(data["hasKey"])
        self.assertFalse(Path(data["agentDir"]).exists())
        async with self.client() as bot:
            second = await bot.run("again", session_key="run")
            other = await bot.run("other", session_key="different")
        self.assertEqual(json.loads(second.content)["history"], ["hello\u2028world", "again"])
        self.assertEqual(json.loads(other.content)["history"], ["other"])
        self.assertEqual(first.usage, {"input": 3, "output": 2})

    async def test_fast_settled_before_ack_and_recovery(self):
        for message in ["fast", "recover"]:
            result = await self.client().run(message, session_key=message)
            self.assertEqual(result.finish_reason, "stop")

    async def test_tools_allowlist_is_forwarded_only_when_configured(self) -> None:
        with_tools = Pi.from_config(
            config_path=str(self.path),
            workspace=str(self.workspace),
            tools=("read", "grep", "find", "ls"),
        )
        result = await with_tools.run("tools", session_key="tools")
        argv = json.loads(result.content)["argv"]
        self.assertEqual("read,grep,find,ls", argv[argv.index("--tools") + 1])
        self.assertIn("--no-extensions", argv)

        plain = await self.client().run("plain", session_key="plain")
        self.assertNotIn("--tools", json.loads(plain.content)["argv"])

        no_tools = Pi.from_config(
            config_path=str(self.path), workspace=str(self.workspace), tools=()
        )
        result = await no_tools.run("no-tools", session_key="no-tools")
        argv = json.loads(result.content)["argv"]
        self.assertIn("--no-tools", argv)
        self.assertNotIn("--tools", argv)

    async def test_pi_subprocess_does_not_inherit_parent_secrets(self) -> None:
        with patch.dict(
            os.environ,
            {
                "TESTING_AGENT_WORKER_TOKEN": "SECRET-MARKER",
                "AWS_SECRET_ACCESS_KEY": "SECRET-MARKER",
                "PI_ALLOWED_SETTING": "visible",
            },
        ):
            result = await self.client().run("env", session_key="env")

        child_env = json.loads(result.content)["env"]
        self.assertNotIn("TESTING_AGENT_WORKER_TOKEN", child_env)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", child_env)
        self.assertEqual("visible", child_env.get("PI_ALLOWED_SETTING"))
        self.assertEqual("secret", child_env["MTX_PI_API_KEY"])
        self.assertIn("PATH", child_env)

    async def test_truncation_cannot_be_published_as_a_complete_artifact(self):
        with self.assertRaisesRegex(AgentOutputError, "截断"):
            await self.client().run("length", session_key="run")

    async def test_errors_never_expose_provider_details(self):
        for message in [
            "error",
            "aborted",
            "reject",
            "handled",
            "invalid",
            "crash",
            "bad_ack",
            "bad_record",
        ]:
            with self.subTest(message=message), self.assertRaises(RuntimeError) as caught:
                await self.client().run(message, session_key=message)
            self.assertNotIn("SECRET", str(caught.exception))
        self.assertFalse(children.pids)

    async def test_idle_timeout_reaps_process(self):
        with self.assertRaisesRegex(TimeoutError, "模型输出空闲超过 0.3 秒"):
            async with asyncio.timeout(2):
                await self.client().run("timeout", session_key="run")
        pid = int((self.workspace / "pid").read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertFalse(children.pids)

    async def test_total_deadline_and_cancellation_reap_process(self):
        self.config.update(run_timeout_seconds=0.2, stream_idle_timeout_seconds=30)
        self.save()
        with self.assertRaisesRegex(TimeoutError, "模型执行超过 0.2 秒"):
            async with asyncio.timeout(2):
                await self.client().run("timeout", session_key="run")
        self.config["run_timeout_seconds"] = 30
        self.save()
        pending = asyncio.create_task(self.client().run("timeout", session_key="cancel"))
        await asyncio.sleep(0.1)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertFalse(children.pids)

    async def test_shutdown_before_spawn_refuses_pi(self):
        registry = ChildRegistry()
        registry.shutdown(lambda: None)
        with (
            patch("testing_agent_ai_worker.agent.pi.children", registry),
            patch.object(asyncio, "create_subprocess_exec") as spawn,
            self.assertRaisesRegex(RuntimeError, "shutting down"),
        ):
            await self.client().run("timeout", session_key="stop")
        spawn.assert_not_awaited()

    async def test_shutdown_between_spawn_and_registration_reaps_before_exit(self):
        registry = ChildRegistry()
        spawn = asyncio.create_subprocess_exec
        exits = []
        processes = []

        async def interrupted(*args, **kwargs):
            child = await spawn(*args, **kwargs)
            processes.append(child)
            registry.shutdown(lambda: exits.append(child.returncode))
            self.assertFalse(exits)
            return child

        with (
            patch("testing_agent_ai_worker.agent.pi.children", registry),
            patch.object(asyncio, "create_subprocess_exec", interrupted),
            self.assertRaisesRegex(RuntimeError, "shutting down"),
        ):
            await self.client().run("timeout", session_key="stop")
        self.assertEqual(exits, [-9])
        self.assertFalse(registry.pids)
        with self.assertRaises(ProcessLookupError):
            os.killpg(processes[0].pid, 0)

    def test_startup_version_check(self):
        check_runtime(self.config["executable"])
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            check_runtime(str(self.root / "missing"))

    def test_startup_version_check_does_not_inherit_parent_secrets(self):
        with (
            patch.dict(
                os.environ,
                {
                    "TESTING_AGENT_WORKER_TOKEN": "SECRET-MARKER",
                    "AWS_SECRET_ACCESS_KEY": "SECRET-MARKER",
                    "PI_ALLOWED_SETTING": "visible",
                },
            ),
            patch("testing_agent_ai_worker.agent.pi.run_child") as run,
        ):
            run.return_value.stdout = "1.3.0\n"
            check_runtime(self.config["executable"])

        env = run.call_args.kwargs["env"]
        self.assertNotIn("TESTING_AGENT_WORKER_TOKEN", env)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", env)
        self.assertEqual("visible", env.get("PI_ALLOWED_SETTING"))
        self.assertIn("PATH", env)
