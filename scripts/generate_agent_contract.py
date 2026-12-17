"""Build the offline MTX v1 contract. Never infer access from existing user routes."""

import argparse
import json
import re
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "apps/cli/internal/catalog/contract.json"
TEXT = {"type": "string"}
ID = {"type": "string", "minLength": 1}
POSITIVE = {"type": "integer", "minimum": 1}
TIME = {"type": "string", "format": "date-time"}
# Each command explicitly selects a route, projection and optional pagination bound.
QUERIES = {
    "auth.whoami": ("/user", "userId name", None),
    "project.list": ("/projects", "projectId name", None),
    "sprint.list": (
        "/projects/{projectId}/sprints",
        "sprintId projectId name status",
        None,
    ),
    "requirement.list": (
        "/sprints/{sprintId}/requirements",
        "requirementId sprintId name documentType updatedAt",
        100,
    ),
    "requirement.get": (
        "/requirements/{requirementId}",
        "requirementId sprintId name documentType documentHash documentContent updatedAt",
        None,
    ),
    "case.list": (
        "/projects/{projectId}/function-test-cases",
        "caseId suiteId requirementId title priority invalidatedAt updatedAt",
        200,
    ),
    "case.get": (
        "/function-test-cases/{caseId}",
        "caseId suiteId title module preconditions steps expectedResults priority invalidatedAt updatedAt",
        None,
    ),
}


def obj(**properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def field(name):
    if name.endswith("Id"):
        return ID
    if name in ("updatedAt", "invalidatedAt"):
        return {"type": ["string", "null"], "format": "date-time"}
    if name == "status":
        return {"enum": ["planned", "running", "completed"]}
    return TEXT


def query(name, path, projection, limit, scope=None):
    domain = name.split(".")[0]
    scope = scope or ("self" if domain == "auth" else domain) + ":read"
    row = (
        obj(**{key: field(key) for key in projection.split()})
        if isinstance(projection, str)
        else projection
    )
    if name.endswith((".list", ".models")):
        row = obj(
            items={"type": "array", "items": row},
            total={"type": "integer", "minimum": 0},
        )
    params = {}
    for key in re.findall(r"{(\w+)}", path):
        params[key.removesuffix("Id")] = {"in": "path", "name": key, "schema": ID}
    if limit:
        params["page"] = {
            "in": "query",
            "name": "page",
            "schema": {**POSITIVE, "default": 1},
        }
        params["page-size"] = {
            "in": "query",
            "name": "pageSize",
            "schema": {**POSITIVE, "maximum": limit, "default": 20},
        }
    if name == "generation.plan":
        params["goal"]["schema"] = {
            "type": "string",
            "enum": ["requirement_analysis", "case_names", "detailed_cases"],
        }
        params["regenerate"] = {
            "in": "query",
            "name": "regenerate",
            "schema": {"type": "boolean", "default": False},
        }
    if name == "case.list":
        params["requirement"] = {"in": "query", "name": "requirementId", "schema": ID}
        params["invalidated"] = {
            "in": "query",
            "name": "invalidated",
            "schema": {"type": "boolean"},
        }
    request = obj(**{flag: p["schema"] for flag, p in params.items()})
    request["required"] = [flag for flag, p in params.items() if p["in"] == "path"]
    return {
        "request": request,
        "method": "GET",
        "path": "/v1/agent" + path,
        "scope": scope,
        "available": True,
        "parameters": params,
        "response": success(row),
    }


def success(data):
    return obj(code={"const": 0}, message=TEXT, data=data)


def generation_commands():
    graph = "/requirements/{requirementId}/generation"
    stage_path = graph + "/{kind}/stages/{stage}"
    candidates = stage_path + "/candidates"
    string_list = {"type": "array", "items": TEXT}
    nullable = {"type": ["string", "null"]}
    boolean = {"type": "boolean"}
    kind = {"enum": ["requirement_analysis", "function", "api", "ui", "perf"]}
    stage = dict(
        kind=kind,
        stage=ID,
        label=TEXT,
        state={
            "enum": [
                "approved",
                "draft",
                "invalid",
                "running",
                "failed",
                "not_started",
                "imported",
            ]
        },
        configured=boolean,
        requiredStages=string_list,
        optionalStages=string_list,
        continuationStage=nullable,
        activeRunId=nullable,
    )
    summary = dict(
        candidateId=ID,
        snapshotId=ID,
        generationMode={"enum": ["trial", "current"]},
        disposition={"enum": ["available", "rejected"]},
        isCurrent=boolean,
        createdAt=TIME,
    )
    basis = obj(chainKind=ID, stage=ID, candidateId=ID, snapshotId=ID, direct=boolean)
    detail = obj(
        **summary,
        requirementId=ID,
        kind=kind,
        stage=ID,
        format=TEXT,
        content=TEXT,
        basisSources={"type": "array", "items": basis},
    )
    run_path = "/generation/runs/{attemptId}"
    count = {"type": "integer", "minimum": 0}
    progress = obj(
        attemptId=ID,
        requirementId=ID,
        kind=kind,
        stage=ID,
        status={
            "enum": [
                "pending",
                "claimed",
                "running",
                "success",
                "failed",
                "error",
                "canceled",
            ]
        },
        completedModules=count,
        totalModules=count,
        candidateId=nullable,
        failureReason=nullable,
    )
    run = query(
        "generation.run",
        stage_path + "/runs",
        obj(requestId=ID, attemptId=ID, replayed=boolean),
        None,
        "generation:run",
    )
    run["method"] = "POST"
    for flag, key in [
        ("connection", "connectionId"),
        ("request-id", "requestId"),
        ("repository", "sourceRepositoryId"),
    ]:
        schema = (
            {
                "type": "string",
                "pattern": r"^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$",
            }
            if flag == "request-id"
            else ID
        )
        run["parameters"][flag] = {"in": "body", "name": key, "schema": schema}
        run["request"]["properties"][flag] = schema
    run["request"]["required"].extend(["connection", "request-id"])
    cancel = query(
        "generation.cancel", run_path + "/cancel", progress, None, "generation:cancel"
    )
    cancel["method"] = "POST"
    wait = query("generation.wait", run_path, progress, None)
    timeout = {**POSITIVE, "maximum": 3600, "default": 60}
    wait["parameters"]["timeout"] = {
        "in": "local",
        "name": "timeout",
        "schema": timeout,
    }
    wait["request"]["properties"]["timeout"] = timeout
    external = graph + "/function/stages/{stage}/external"
    ticket = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
    prepare = query(
        "external.prepare",
        external,
        obj(
            attemptId=ticket,
            requirementId=ID,
            stage=ID,
            skill=ID,
            rulesHash=ID,
            instructions=ID,
            outputSchema=ID,
            inputs=ID,
        ),
        None,
        "generation:external",
    )
    submit = query(
        "external.submit",
        external,
        obj(attemptId=ticket, candidateId=ID, replayed=boolean),
        None,
        "generation:external",
    )
    submit["method"] = "POST"
    for flag, key, shape in [("attempt", "attemptId", ticket), ("file", "content", ID)]:
        submit["parameters"][flag] = {"in": "body", "name": key, "schema": shape}
        submit["request"]["properties"][flag] = shape
        submit["request"]["required"].append(flag)
    submit["parameters"]["file"]["source"] = "utf8-json-file"
    review_path = (
        graph
        + "/function/stages/{stage}/candidates/{candidateId}/snapshots/{snapshotId}/review"
    )
    check_scope = "generation:self-check"
    question = obj(
        id=ID,
        location=ID,
        question=ID,
        critical=boolean,
        route={"enum": ["current", "material", "scope"]},
    )
    answer = obj(
        id=ID,
        answer=ID,
        source={"enum": ["user_relay", "document", "code", "history", "inference"]},
        evidence=ID,
    )
    check = obj(
        candidateId=ID,
        snapshotId=ID,
        round=count,
        state={
            "enum": [
                "unchecked",
                "ask_user",
                "investigate",
                "upstream",
                "ready",
                "user_decision",
                "limit",
                "revised",
            ]
        },
        summary=nullable,
        suggestion=nullable,
        questions={"type": "array", "items": question},
        answers={"type": "array", "items": answer},
        parentId=nullable,
        childId=nullable,
    )
    record = query("review.record", review_path, check, None, check_scope)
    record["method"] = "POST"
    review_prepare = query(
        "review.prepare",
        review_path + "/revision",
        prepare["response"]["properties"]["data"],
        None,
        check_scope,
    )
    review_submit = query(
        "review.submit",
        review_path + "/revision",
        submit["response"]["properties"]["data"],
        None,
        check_scope,
    )
    review_submit["method"] = "POST"
    for op, flags in [(record, ["file"]), (review_submit, ["attempt", "file"])]:
        for flag in flags:
            op["parameters"][flag] = submit["parameters"][flag]
            op["request"]["properties"][flag] = submit["request"]["properties"][flag]
            op["request"]["required"].append(flag)
    step = obj(
        kind=kind,
        stage=ID,
        action={
            "enum": [
                "reuse",
                "inspect",
                "wait",
                "configure",
                "invalid",
                "failed",
                "generate",
                "blocked",
                "missing_document",
            ]
        },
        currentCandidateId=nullable,
        activeAttemptId=nullable,
        availableCount=count,
        optionalStages=string_list,
    )
    plan = obj(
        requirementId=ID,
        goal=ID,
        regenerate=boolean,
        nextStage=nullable,
        steps={"type": "array", "items": step},
    )
    return {
        "generation.plan": query(
            "generation.plan", graph + "/plans/{goal}", plan, None
        ),
        "review.get": query("review.get", review_path, check, None, check_scope),
        "review.record": record,
        "review.prepare": review_prepare,
        "review.submit": review_submit,
        "external.prepare": prepare,
        "external.submit": submit,
        "generation.models": query(
            "generation.models",
            "/projects/{projectId}/generation/models",
            "connectionId name",
            None,
            "generation:run",
        ),
        "generation.run": run,
        "generation.progress": query("generation.progress", run_path, progress, None),
        "generation.wait": wait,
        "generation.cancel": cancel,
        "generation.graph": query(
            "generation.graph",
            graph,
            obj(requirementId=ID, stages={"type": "array", "items": obj(**stage)}),
            None,
        ),
        "generation.status": query(
            "generation.status",
            stage_path,
            obj(**stage, requirementId=ID, currentCandidateId=nullable),
            None,
        ),
        "candidate.list": query(
            "candidate.list", candidates, obj(**summary), 100, "generation:read"
        ),
        "candidate.get": query(
            "candidate.get", candidates + "/{candidateId}", detail, None
        ),
    }


def creation_commands():
    commands = {}
    for kind, parent in (("sprint","project"),("requirement","sprint")):
        for action in ("preview","create"):
            name = kind+"."+action
            path = QUERIES[kind+".list"][0]
            fields = dict(projectId=ID, requestId=ID)
            if action == "preview":
                path += "/preview"
                fields.update(parentId=ID,name=ID,summary=TEXT,previewToken=ID)
            else:
                fields.update(sprintId=ID,replayed={"type":"boolean"})
                if kind=="requirement":
                    fields["requirementId"]=ID
            cmd=query(name,path,obj(**fields),None,kind+":create")
            cmd["method"]="POST"
            for flag,wire,schema in (
                ("file","content",ID),
                ("request-id","requestId",{"type":"string","pattern":"^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"}),
                ("preview","previewToken",{"type":"string","pattern":"^[a-f0-9]{64}$"}),
            ):
                if flag=="preview" and action=="preview":
                    continue
                cmd["parameters"][flag]={"in":"body","name":wire,"schema":schema}
                cmd["request"]["properties"][flag]=schema
                cmd["request"]["required"].append(flag)
            cmd["parameters"]["file"]["source"]="utf8-json-file"
            commands[name]=cmd
    return commands


def build():
    commands = {name: query(name, *args) for name, args in QUERIES.items()}
    commands.update(generation_commands())
    commands.update(creation_commands())
    scopes = sorted({cmd["scope"] for cmd in commands.values()} - {"self:read"})
    pairs = {
        "type": "array",
        "minItems": 1,
        "uniqueItems": True,
        "items": obj(projectId=ID, operation={"enum": scopes}),
    }
    requested = {
        "type": "array",
        "minItems": 1,
        "uniqueItems": True,
        "items": {"enum": scopes},
    }
    auth = {
        "device.request": obj(clientName=ID, operations=requested),
        "device.response": success(
            obj(
                deviceCode=ID,
                userCode=ID,
                verificationUri={
                    "type": "string",
                    "format": "uri",
                    "pattern": "^https://",
                },
                expiresIn=POSITIVE,
                interval=POSITIVE,
            )
        ),
        "inspect.request": obj(userCode=ID),
        "inspect.response": success(
            obj(requestId=ID, clientName=ID, operations=requested, expiresAt=TIME)
        ),
        "decision.request": {
            "oneOf": [
                obj(
                    requestId=ID,
                    decision={"const": "approve"},
                    pairs=pairs,
                    expiresAt=TIME,
                ),
                obj(requestId=ID, decision={"const": "deny"}),
            ]
        },
        "decision.response": success(obj(state={"enum": ["approved", "denied"]})),
        "exchange.request": obj(deviceCode=ID),
        "exchange.response": success(
            {
                "oneOf": [
                    obj(state={"enum": ["pending", "slow_down"]}, interval=POSITIVE),
                    obj(
                        state={"const": "issued"},
                        accessToken=ID,
                        grantId=ID,
                        expiresAt=TIME,
                    ),
                ]
            }
        ),
        "pat.request": obj(name=ID, pairs=pairs, expiresAt=TIME),
        "pat.response": success(obj(grantId=ID, pat=ID, expiresAt=TIME)),
        "revoke.response": success(obj(revokedAt=TIME)),
        "error": obj(code=POSITIVE, message=ID, data={"type": "null"}),
    }
    return {"version": 1, "commands": commands, "schemas": auth}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = (
        json.dumps(build(), sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
    if args.check:
        if not TARGET.exists() or TARGET.read_bytes() != output:
            parser.error(
                "stale MTX contract, run python3 scripts/generate_agent_contract.py"
            )
    else:
        TARGET.write_bytes(output)
