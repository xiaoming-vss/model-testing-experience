"""Map an adopted ``ui_test_surface/1.0`` artifact to element-library writes.

The mapper is intentionally pure: it decides page groups, element names,
locator choices, verification status and skip reasons without touching the
database. The element service applies the plan under a repository lock.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SURFACE_SCHEMA = "ui_test_surface/1.0"
SUPPORTED_LOCATOR_TYPES = frozenset(
    {"css", "xpath", "text", "placeholder", "label", "test_id", "role"}
)
SKIP_AMBIGUOUS = "ambiguous"
SKIP_MISSING = "missing"
SKIP_NO_LOCATOR = "no_locator"
SKIP_PARAMETERIZED = "parameterized"
SKIP_LOCATOR_TOO_LONG = "locator_too_long"
SKIP_UNSUPPORTED_LOCATOR = "unsupported_locator"
SKIP_DUPLICATE = "duplicate"
SKIP_INVALID_ROUTE = "invalid_route"

MAX_NAME = 120
MAX_SCOPE = 255
MAX_ROUTE = 512
MAX_LOCATOR = 4096


@dataclass(frozen=True)
class ElementSpec:
    name: str
    scope: str
    locator_type: str
    locator_value: str
    verified: bool


@dataclass(frozen=True)
class SkippedElement:
    control_id: str
    name: str
    page_id: str
    route_template: str
    reason: str


@dataclass(frozen=True)
class PageGroupPlan:
    route_template: str
    name: str
    elements: tuple[ElementSpec, ...]
    skipped: tuple[SkippedElement, ...]


@dataclass(frozen=True)
class SurfaceImportPlan:
    groups: tuple[PageGroupPlan, ...]
    skipped: tuple[SkippedElement, ...]


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _route(page: dict[str, Any]) -> str:
    value = page.get("route")
    return value.strip() if isinstance(value, str) else ""


def _valid_route(route: str) -> bool:
    return (
        len(route) <= MAX_ROUTE
        and route.startswith("/")
        and not route.startswith("//")
        and not any(character in "?#\\" or character.isspace() for character in route)
        and route.isprintable()
    )


def _container_names(surface: dict[str, Any]) -> dict[str, str]:
    names: dict[str, str] = {}
    for row in surface.get("containers", []):
        if not isinstance(row, dict):
            continue
        container_id = row.get("containerId")
        if isinstance(container_id, str) and container_id:
            names[container_id] = _text(row.get("semanticName"), MAX_SCOPE)
    return names


def _page_scope(page: dict[str, Any]) -> str:
    return _text(page.get("title"), MAX_SCOPE) or _text(page.get("route"), MAX_SCOPE)


def _normalize_locator_type(value: Any) -> str:
    locator_type = str(value or "").strip().lower()
    return "test_id" if locator_type == "testid" else locator_type


def _locator_score(candidate: dict[str, Any]) -> int:
    score = 0
    if candidate.get("evidenceType") == "runtime":
        score += 4
    if candidate.get("confirmed") is True:
        score += 3
    if _normalize_locator_type(candidate.get("locatorType")) == "test_id":
        score += 2
    if candidate.get("stability") == "stable":
        score += 1
    return score


def _choose_locator(control: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """Return the best candidate and whether runtime evidence made it verified."""
    verification = control.get("verification")
    status = verification.get("status") if isinstance(verification, dict) else None
    if status in {SKIP_AMBIGUOUS, SKIP_MISSING}:
        return None, False
    verified_locator = verification.get("locator") if isinstance(verification, dict) else None
    if (
        status == "confirmed"
        and isinstance(verified_locator, dict)
        and verified_locator.get("locatorValue")
    ):
        return verified_locator, True

    candidates = [
        item
        for item in control.get("locatorCandidates", [])
        if isinstance(item, dict) and item.get("locatorValue")
    ]
    if not candidates:
        return None, False
    chosen = max(candidates, key=_locator_score)
    return chosen, chosen.get("evidenceType") == "runtime" and chosen.get("confirmed") is True


def _element_name(control: dict[str, Any], control_id: str) -> str:
    return (
        _text(control.get("semanticName"), MAX_NAME)
        or _text(control.get("visibleText"), MAX_NAME)
        or _text(control.get("label"), MAX_NAME)
        or control_id
    )


def _element_spec(
    control: dict[str, Any],
    *,
    control_id: str,
    page: dict[str, Any],
    container_names: dict[str, str],
    verified: bool,
) -> ElementSpec | tuple[str, str]:
    """Return a writable element or ``(name, skip reason)``."""
    name = _element_name(control, control_id)
    container_id = control.get("containerId")
    scope = (
        container_names.get(container_id, "") if isinstance(container_id, str) else ""
    ) or _page_scope(page)
    locator = control.get("locator")
    if not isinstance(locator, dict):
        locator, verified = _choose_locator(control)
    if locator is None:
        verification = control.get("verification")
        status = verification.get("status") if isinstance(verification, dict) else None
        reason = status if status in {SKIP_AMBIGUOUS, SKIP_MISSING} else SKIP_NO_LOCATOR
        return name, reason
    locator_type = _normalize_locator_type(locator.get("locatorType"))
    raw_locator = locator.get("locatorValue")
    locator_value = _text(raw_locator, MAX_LOCATOR)
    if locator_type not in SUPPORTED_LOCATOR_TYPES:
        return name, SKIP_UNSUPPORTED_LOCATOR
    if not locator_value or len(str(raw_locator)) > MAX_LOCATOR:
        return name, SKIP_LOCATOR_TOO_LONG
    if "{{" in locator_value or "}}" in locator_value:
        return name, SKIP_PARAMETERIZED
    return ElementSpec(
        name=name or control_id,
        scope=scope,
        locator_type=locator_type,
        locator_value=locator_value,
        verified=verified,
    )


def build_import_plan(surface: dict[str, Any]) -> SurfaceImportPlan:
    """Build deterministic per-route groups from a validated surface artifact."""
    if surface.get("schemaVersion") != SURFACE_SCHEMA:
        raise ValueError("元素清单版本不支持")
    pages = [row for row in surface.get("pages", []) if isinstance(row, dict)]
    page_by_id = {
        _text(page.get("pageId"), MAX_NAME): page
        for page in pages
        if _text(page.get("pageId"), MAX_NAME)
    }
    containers = _container_names(surface)

    groups: dict[str, dict[str, Any]] = {}
    for page in pages:
        route = _route(page)
        if not _valid_route(route):
            continue
        groups.setdefault(
            route,
            {
                "name": _text(page.get("title"), MAX_NAME) or route[:MAX_NAME],
                "elements": [],
                "skipped": [],
            },
        )

    skipped: list[SkippedElement] = []
    for control in surface.get("controls", []):
        if not isinstance(control, dict):
            continue
        page_id = _text(control.get("pageId"), MAX_NAME)
        control_id = _text(control.get("controlId"), MAX_NAME)
        page_row = page_by_id.get(page_id)
        route = _route(page_row) if page_row is not None else ""
        name = _element_name(control, control_id)
        if page_row is None or route not in groups:
            skipped.append(
                SkippedElement(
                    control_id=control_id,
                    name=name,
                    page_id=page_id,
                    route_template=route,
                    reason=SKIP_INVALID_ROUTE,
                )
            )
            continue
        result = _element_spec(
            control,
            control_id=control_id,
            page=page_row,
            container_names=containers,
            verified=False,
        )
        if isinstance(result, tuple):
            groups[route]["skipped"].append(
                SkippedElement(
                    control_id=control_id,
                    name=result[0],
                    page_id=page_id,
                    route_template=route,
                    reason=result[1],
                )
            )
        else:
            groups[route]["elements"].append((result, control_id, page_id))

    runtime = surface.get("runtimeVerification")
    runtime_controls = runtime.get("controls", []) if isinstance(runtime, dict) else []
    for control in runtime_controls:
        if not isinstance(control, dict):
            continue
        page_id = _text(control.get("pageId"), MAX_NAME)
        control_id = _text(control.get("runtimeControlId"), MAX_NAME)
        page_row = page_by_id.get(page_id)
        route = _route(page_row) if page_row is not None else ""
        name = _element_name(control, control_id)
        if page_row is None or route not in groups:
            skipped.append(
                SkippedElement(
                    control_id=control_id,
                    name=name,
                    page_id=page_id,
                    route_template=route,
                    reason=SKIP_INVALID_ROUTE,
                )
            )
            continue
        result = _element_spec(
            control,
            control_id=control_id,
            page=page_row,
            container_names=containers,
            verified=True,
        )
        if isinstance(result, tuple):
            groups[route]["skipped"].append(
                SkippedElement(
                    control_id=control_id,
                    name=result[0],
                    page_id=page_id,
                    route_template=route,
                    reason=result[1],
                )
            )
        else:
            groups[route]["elements"].append((result, control_id, page_id))

    planned_groups: list[PageGroupPlan] = []
    for route, bucket in groups.items():
        seen: set[tuple[str, str, str]] = set()
        elements: list[ElementSpec] = []
        skipped_rows = list(bucket["skipped"])
        for element, control_id, page_id in bucket["elements"]:
            key = (element.scope, element.locator_type, element.locator_value)
            if key in seen:
                skipped_rows.append(
                    SkippedElement(
                        control_id=control_id,
                        name=element.name,
                        page_id=page_id,
                        route_template=route,
                        reason=SKIP_DUPLICATE,
                    )
                )
                continue
            seen.add(key)
            elements.append(element)
        if not elements:
            skipped.extend(skipped_rows)
            continue
        skipped.extend(skipped_rows)
        planned_groups.append(
            PageGroupPlan(
                route_template=route,
                name=bucket["name"],
                elements=tuple(elements),
                skipped=tuple(skipped_rows),
            )
        )

    return SurfaceImportPlan(groups=tuple(planned_groups), skipped=tuple(skipped))


def select_plan(plan: SurfaceImportPlan, route_templates: list[str] | None) -> SurfaceImportPlan:
    """Filter a plan to the routes selected in the confirmation step."""
    if route_templates is None:
        return plan
    selected = set(route_templates)
    return SurfaceImportPlan(
        groups=tuple(group for group in plan.groups if group.route_template in selected),
        skipped=tuple(item for item in plan.skipped if item.route_template in selected),
    )
