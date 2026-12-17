"""Launch the worker's full functional pipeline on immutable local fixtures."""

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import tomllib
from testing_agent_ai_worker.agent import create_agent, task_config_path
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.core.errors import AgentOutputError
from testing_agent_ai_worker.models.task import LlmCredentials, Task, TaskPayload
from testing_agent_ai_worker.skill_names import (
    CASE_PLANNING_SKILL,
    DETAILED_CASES_SKILL,
    TEST_POINTS_SKILL,
)
from testing_agent_ai_worker.tasks.functional_case_generate.batch_checkpoint import (
    BatchCheckpoint,
    skill_digest,
)
from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
    _build_functional_case_names_body,
    run_functional_skill_step,
)
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    ValidationContext,
    context,
)

from .suite import ROOT, load_suite, resume_from, sha


def dump(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False)


async def execute(
    key: str,
    trial: int,
    spec: dict,
    auth: dict,
    inputs: Path,
    results: Path,
    slots: asyncio.Semaphore,
    resume: bool,
) -> bool:
    start = time.monotonic()
    sample = inputs / key / "input.json"

    data = json.loads(sample.read_text())
    mat = dump(data["material"])
    analysis = dump(data["scope"])

    run = results / f"{key}-{trial}"
    if resume:
        stage_to_run = resume_from(run, spec)
        if stage_to_run is None:
            return True
    else:
        run.mkdir(parents=True, exist_ok=False)

    def log(event, **fields):
        with (run / "events.jsonl").open("a") as stream:
            stream.write(
                dump(
                    dict(
                        sec=int(time.monotonic() - start),
                        event=event,
                        stage=stage,
                        **fields,
                    )
                )
                + "\n"
            )

    @asynccontextmanager
    async def factory(**kwargs):
        async with create_agent(**kwargs) as agent:

            class Proxy:
                def __getattr__(self, attr):
                    return getattr(agent, attr)

                async def call(self, fn, message, **kw):
                    prompt = message
                    tag = kw.get("session_key", "").split(":")[1:3]
                    for retry in range(4 if resume else 2):
                        uid = uuid.uuid4().hex
                        async with slots:
                            log(
                                "start",
                                uid=uid,
                                phase=tag,
                                digest=sha(prompt.encode()),
                                size=len(prompt),
                                retry=retry,
                            )
                            try:
                                output = await fn(prompt, **kw)
                            except (
                                ConnectionError,
                                TimeoutError,
                                AgentOutputError,
                            ) as e:
                                log(
                                    "transport",
                                    uid=uid,
                                    error=type(e).__name__,
                                    reason=getattr(e, "reason", ""),
                                )
                                if retry == (3 if resume else 1) or (
                                    isinstance(e, AgentOutputError)
                                    and e.reason
                                    not in {"empty_final_response", "error"}
                                ):
                                    raise
                            else:
                                log(
                                    "reply",
                                    uid=uid,
                                    size=len(output.content or ""),
                                    digest=sha((output.content or "").encode()),
                                )
                                return output
                        await asyncio.sleep(5 * 2**retry if resume else 3)

                async def run(self, message, **kw):
                    return await self.call(agent.run, message, **kw)

                async def run_with_subagents(self, message, **kw):
                    return await self.call(agent.run_with_subagents, message, **kw)

            yield Proxy()

    for stage in ("case_names", "detailed_cases"):
        path = run / (stage + ".json")
        if resume and path.exists():
            continue
        ident = uuid.uuid4().hex
        log("begin", session=ident, source=spec["sha256"])
        try:
            with tempfile.TemporaryDirectory(dir=results) as folder:
                w = Path(folder)
                skills = (
                    [TEST_POINTS_SKILL]
                    if stage == "case_names"
                    else [CASE_PLANNING_SKILL, DETAILED_CASES_SKILL]
                )
                for skill in skills:
                    shutil.copytree(
                        Path("../control-plane/default-skills") / skill,
                        w / "skills" / skill,
                    )
                task = Task(
                    task_id=ident,
                    attempt_id=ident,
                    requirement_id=data["requirementId"],
                    task_type="functional_case_generate",
                    current_stage=stage,
                    checkpoint_enabled=True,
                    payload=TaskPayload(
                        source_content=mat,
                        llm_credentials=LlmCredentials(
                            model=auth["modelId"],
                            api_key=auth["apiKey"],
                            base_url=auth["baseUrl"],
                        ),
                    ),
                )
                config = PiConfig.model_validate(
                    {
                        **tomllib.loads(Path("config/worker.toml").read_text())[
                            "agent"
                        ]["pi"],
                        "runtime_root": str(w / "runtime"),
                        "executable": str(Path("node_modules/.bin/pi").resolve()),
                    }
                )
                journal = BatchCheckpoint(
                    run / "checkpoints",
                    [
                        key,
                        trial,
                        stage,
                        spec["sha256"],
                        auth["modelId"],
                        skill_digest(w / "skills"),
                        sha((run / "case_names.json").read_bytes())
                        if stage == "detailed_cases"
                        else None,
                    ],
                )
                context.set(
                    ValidationContext(
                        run / "diagnostics" / ident,
                        lambda e: log(
                            "progress", state=e.get("status"), count=e.get("issueCount")
                        ),
                        ident,
                        ident,
                        checkpoint=journal,
                    )
                )
                with task_config_path(agent_config=config, task=task) as config_path:
                    common = {
                        "workspace": str(w),
                        "config_path": config_path,
                        "session_key": ident,
                        "skill_name": skills[-1],
                        "from_config": factory,
                    }
                    if stage == "case_names":
                        out = await run_functional_skill_step(
                            **common,
                            input_text=_build_functional_case_names_body(
                                source_text=mat, analysis_json=analysis
                            ),
                        )
                    else:
                        out = await run_functional_detailed_case_batches(
                            **common,
                            source_text=mat,
                            requirement_analysis_json=analysis,
                            case_names_json=(run / "case_names.json").read_text(),
                            history_planning=data["history"],
                        )
                    json.loads(out)
                    tmp = path.with_suffix(".partial")
                    tmp.write_text(out)
                    tmp.replace(path)
                    log("complete", digest=sha(out.encode()), restored=journal.hits)
                    print(
                        run.name, stage, "ok", int(time.monotonic() - start), flush=True
                    )
        except Exception as exc:  # noqa: BLE001 - isolate trials and record only safe diagnostics
            import traceback

            frames = [
                Path(f.filename).name + ":" + str(f.lineno)
                for f in traceback.extract_tb(exc.__traceback__)[-6:]
            ]
            log(
                "failure",
                error=type(exc).__name__,
                frames=frames,
                restored=journal.hits if "journal" in locals() else 0,
            )
            print(run.name, stage, type(exc).__name__, frames, flush=True)
            return False
    return True


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the pinned four-requirement suite using the AI Worker Python environment. Read authorized model connection payloads from stdin."
    )
    parser.add_argument("inputs", type=Path)
    parser.add_argument(
        "results", type=Path, help="A new private directory outside version control"
    )
    parser.add_argument("--concurrency", default=12, type=int, choices=range(1, 13))
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify all frozen data without credentials, model calls or writes",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume failed stages only after all trials have stopped",
    )
    args = parser.parse_args()
    inputs, results = args.inputs.resolve(), args.results.resolve()
    manifest = load_suite(inputs)
    if args.check:
        print("Verified", len(manifest["samples"]), "samples")
        return
    if sys.stdin.isatty():
        parser.error("需要通过标准输入传入项目授权连接")
    credentials = json.load(sys.stdin)
    for key, spec in manifest["samples"].items():
        if (
            credentials[key]["modelId"] != spec["model"]
            or not credentials[key]["apiKey"]
        ):
            raise ValueError(f"{key} 模型授权或型号不符合基线")
    os.umask(0o077)
    if not args.resume:
        results.mkdir(parents=True, exist_ok=False)
    else:
        for trial in range(1, manifest["repetitions"] + 1):
            for key, spec in manifest["samples"].items():
                resume_from(results / f"{key}-{trial}", spec)
    os.chdir(ROOT / "apps/ai-worker")
    slots = asyncio.Semaphore(args.concurrency)
    success = await asyncio.gather(
        *(
            execute(
                key,
                trial,
                spec,
                credentials[key],
                inputs,
                results,
                slots,
                args.resume,
            )
            for trial in range(1, manifest["repetitions"] + 1)
            for key, spec in manifest["samples"].items()
        )
    )
    print("finished", sum(success), len(success))
    if not all(success):
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
