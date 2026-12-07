#!/usr/bin/env python3
"""Skill Lift evaluation harness.

What this measures
------------------
"Skill Lift" is the paired difference in task pass rate between running an
agent *with* a skill mounted and running the same agent *without* it.

This repository ships one eval file per skill under
'skills/<skill>/evals/evals.json'.  'scripts/ci_check_evals.py' validates
their structure and coverage, but they are never executed.  This script is
the machinery that executes them, in two modes:

'--mode routing' (cheap, highest-value signal)
    For every eval case the model is shown the catalogue of installed skills
    (name + description, read from SKILL.md frontmatter) plus the user
    prompt, and is asked which skill to load - or none.  The answer is scored
    against the case's 'should_trigger' / 'should_not_trigger' assertions.

    This is the measurement that targets the two published failure modes:

    * a skill stealing another skill's request - SkillsBench
      (arXiv:2602.12670) found 13 of 87 tasks got *worse* once a skill was
      attached;
    * a skill that is never invoked at all - Vercel measured 56% of scenarios
      where no skill was called.

'--mode task' (expensive)
    The case prompt is run through an agent twice - once with the skill
    mounted, once without - and both outputs are graded against the case's
'behavior' / 'output_contains' assertions.  The headline number is the lift
    'pass_rate(with skill) - pass_rate(without skill)'.

    This mode needs an agent harness and a model budget.  When the selected
    backend cannot run, the harness fails loudly instead of skipping.

Backends (pluggable, selected with '--backend')
    anthropic  Messages API over HTTPS, key from ANTHROPIC_API_KEY
    openai     Chat Completions API, key from OPENAI_API_KEY
    cli        an agent CLI on PATH ('claude -p' / 'codex exec')
    stub       deterministic offline backend for tests and '--dry-run'

API keys are read from the environment only.  They are never printed, logged
or written to the cache or the report.

Usage
-----
    python scripts/eval_skill_lift.py --dry-run
    python scripts/eval_skill_lift.py --mode routing --backend anthropic
    python scripts/eval_skill_lift.py --mode task --backend cli --max-cases 10
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:  # reuse the repository's own frontmatter parser when available
    from skill_frontmatter import read_frontmatter as _repo_read_frontmatter  # noqa: E402
except Exception:  # pragma: no cover - the helper is optional at runtime
    _repo_read_frontmatter = None

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is a core dependency
    yaml = None

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SKILLS_DIR = REPO_ROOT / "skills"
DEFAULT_CACHE_PATH = REPO_ROOT / ".eval_cache" / "skill_lift_cache.jsonl"
DEFAULT_SEED = 20240917
TOOL_NAME = "eval_skill_lift"
TOOL_VERSION = "1.0.0"

EXIT_OK = 0
EXIT_THRESHOLD = 1
EXIT_CONFIG = 2
EXIT_HARNESS = 3

# Markdown code span, built without a literal backtick in this source file.
TICK = chr(96)

KNOWN_ASSERTION_TYPES = (
    "should_trigger",
    "should_not_trigger",
    "behavior",
    "output_contains",
)

# Routing prompt markers.  They are stable so that the offline stub backend
# can parse the same prompt the real backends receive.
ROUTING_MARKER_SKILLS = "### Installed skills"
ROUTING_MARKER_REQUEST = "### User request"
ROUTING_MARKER_TASK = "### Task"

ROUTING_SYSTEM = (
    "You are a skill router for a library of Agent Skills. "
    "You read a request and a catalogue of installed skills, then decide which "
    "single skill should be loaded to handle the request, or none if no "
    "installed skill fits. Answer with JSON only."
)

TASK_SYSTEM = (
    "You are a computational biology assistant. Answer the user's request "
    "accurately and concretely, using the reference material available to you."
)

JUDGE_MARKER_ASSERTION = "### Assertion"
JUDGE_MARKER_OUTPUT = "### Candidate output"
JUDGE_MARKER_TASK = "### Task"

# Characters of SKILL.md body injected into the with-skill condition.
MAX_SKILL_CHARS = 12000
MAX_REFERENCE_CHARS = 4000
MAX_REFERENCES = 5

# The offline stub needs a minimum keyword overlap before it claims a skill.
# It is a smoke-test heuristic, not a model.
STUB_MIN_OVERLAP = 3


class HarnessError(RuntimeError):
    """Configuration or input error that the operator has to fix."""


class BackendUnavailable(HarnessError):
    """The selected backend cannot run (missing key, missing CLI, bad reply)."""


# ---------------------------------------------------------------------------
# Frontmatter / catalogue
# ---------------------------------------------------------------------------


def _fallback_frontmatter(raw: str) -> dict[str, Any]:
    """Parse the handful of frontmatter fields we need without PyYAML.

    Only flat 'key: value' lines are understood.  Good enough for 'name' and
    'description' when PyYAML is unavailable.
    """
    data: dict[str, Any] = {}
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        data[key] = value
    return data


def read_frontmatter(path: Path) -> dict[str, Any]:
    """Read a SKILL.md frontmatter mapping.

    Prefers the repository's own parser so that the catalogue this harness
    sees is the catalogue the validators see.
    """
    if _repo_read_frontmatter is not None:
        data = _repo_read_frontmatter(path)
        if data:
            return data
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
    if end is None:
        return {}
    raw = "\n".join(lines[1:end])
    if yaml is None:
        return _fallback_frontmatter(raw)
    try:
        parsed = yaml.safe_load(raw)
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def read_skill_body(path: Path) -> str:
    """Return the SKILL.md body with the frontmatter stripped."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[index + 1 :])
    return text


@dataclass(frozen=True)
class SkillInfo:
    """One installed skill, as the host sees it in the skill listing."""

    name: str
    description: str
    path: Path


def build_catalogue(skills_dir: Path) -> dict[str, SkillInfo]:
    """Build the skill catalogue from SKILL.md frontmatter.

    Only the listing fields matter here: 'name' and 'description' are
    exactly what a host puts into the model context at session start.
    """
    catalogue: dict[str, SkillInfo] = {}
    if not skills_dir.is_dir():
        raise HarnessError(f"skills directory not found: {skills_dir}")
    for skill_dir in sorted(skills_dir.iterdir()):
        if not skill_dir.is_dir() or skill_dir.name.startswith((".", "_")):
            continue
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            continue
        frontmatter = read_frontmatter(skill_md)
        name = str(frontmatter.get("name") or skill_dir.name).strip()
        description = " ".join(str(frontmatter.get("description") or "").split())
        catalogue[name] = SkillInfo(name=name, description=description, path=skill_dir)
    if not catalogue:
        raise HarnessError(f"no skills found under {skills_dir}")
    return catalogue


def select_installed(
    catalogue: dict[str, SkillInfo], installed: Optional[Sequence[str]]
) -> dict[str, SkillInfo]:
    """Restrict the catalogue to the subset the operator claims to have installed.

    This is how the repository's "install 2-3 skills per workflow" claim gets
    tested: a skill that is not installed cannot be routed to.
    """
    if not installed:
        return dict(catalogue)
    wanted = {name.strip() for name in installed if name.strip()}
    unknown = sorted(wanted - set(catalogue))
    if unknown:
        raise HarnessError(
            "--installed names skills that are not in the catalogue: " + ", ".join(unknown)
        )
    if not wanted:
        raise HarnessError("--installed was given but resolved to an empty set")
    return {name: catalogue[name] for name in sorted(wanted)}


# ---------------------------------------------------------------------------
# Eval cases
# ---------------------------------------------------------------------------


@dataclass
class EvalCase:
    """One eval case, plus the routing facts derived from its assertions."""

    skill_name: str
    raw_id: Any
    prompt: str
    expected_output: str
    assertions: list[dict[str, Any]]
    preferred_targets: list[str] = field(default_factory=list)

    @property
    def case_id(self) -> str:
        return f"{self.skill_name}#{self.raw_id}"

    @property
    def wants_skill(self) -> bool:
        """The owning skill is expected to handle this request."""
        return any(
            assertion.get("type") == "should_trigger"
            and assertion.get("value") is not False
            for assertion in self.assertions
        )

    @property
    def forbids_skill(self) -> bool:
        """The owning skill must NOT handle this request (near-miss case)."""
        return any(
            assertion.get("type") == "should_not_trigger" for assertion in self.assertions
        )

    @property
    def gradeable_for_routing(self) -> bool:
        return self.wants_skill or self.forbids_skill

    @property
    def gradeable_for_task(self) -> bool:
        return any(
            assertion.get("type") in ("behavior", "output_contains")
            for assertion in self.assertions
        )


@dataclass
class EvalLoadResult:
    cases: list[EvalCase]
    skills_without_evals: list[str]
    problems: list[str]


def _mentioned_skills(text: str, catalogue: dict[str, SkillInfo], owner: str) -> list[str]:
    """Skill names from the catalogue that are named in 'text'."""
    found = []
    for name in sorted(catalogue):
        if name == owner:
            continue
        pattern = r"(?<![A-Za-z0-9-])" + re.escape(name) + r"(?![A-Za-z0-9-])"
        if re.search(pattern, text, re.IGNORECASE):
            found.append(name)
    return found


def load_eval_cases(skills_dir: Path, catalogue: dict[str, SkillInfo]) -> EvalLoadResult:
    """Load and validate every eval file under 'skills_dir'.

    Structural rules mirror 'scripts/ci_check_evals.py' so that the harness
    never runs on a case the CI checker would have rejected.
    """
    cases: list[EvalCase] = []
    problems: list[str] = []
    without_evals: list[str] = []

    if not skills_dir.is_dir():
        raise HarnessError(f"skills directory not found: {skills_dir}")

    for skill_dir in sorted(skills_dir.iterdir()):
        if not skill_dir.is_dir() or skill_dir.name.startswith((".", "_")):
            continue
        name = skill_dir.name
        evals_path = skill_dir / "evals" / "evals.json"
        if not evals_path.is_file():
            without_evals.append(name)
            continue
        try:
            data = json.loads(evals_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
            problems.append(f"{name}: cannot read evals/evals.json ({exc})")
            continue
        if not isinstance(data, dict):
            problems.append(f"{name}: top level of evals.json must be an object")
            continue
        if data.get("skill_name") != name:
            problems.append(
                "{}: skill_name ({!r}) does not match the directory".format(
                    name, data.get("skill_name")
                )
            )
            continue
        raw_cases = data.get("evals")
        if not isinstance(raw_cases, list):
            problems.append(f"{name}: evals must be a list")
            continue
        seen: set[str] = set()
        for position, raw_case in enumerate(raw_cases, 1):
            if not isinstance(raw_case, dict):
                problems.append(f"{name}: case #{position} is not an object")
                continue
            case_id = raw_case.get("id")
            if case_id is None:
                problems.append(f"{name}: case #{position} has no id")
                continue
            key = str(case_id)
            if key in seen:
                problems.append(f"{name}: duplicate case id {key!r}")
                continue
            seen.add(key)
            prompt = str(raw_case.get("prompt") or "").strip()
            if not prompt:
                problems.append(f"{name}: case {key} has no prompt")
                continue
            expected = str(raw_case.get("expected_output") or "").strip()
            if not expected:
                problems.append(f"{name}: case {key} has no expected_output")
                continue
            assertions = raw_case.get("assertions") or []
            if not isinstance(assertions, list):
                problems.append(f"{name}: case {key} assertions must be a list")
                continue
            clean: list[dict[str, Any]] = []
            for assertion in assertions:
                if not isinstance(assertion, dict):
                    problems.append(
                        f"{name}: case {key} has a non-object assertion"
                    )
                    continue
                kind = assertion.get("type")
                if kind not in KNOWN_ASSERTION_TYPES:
                    problems.append(
                        f"{name}: case {key} has unknown assertion type {kind!r}"
                    )
                    continue
                clean.append(dict(assertion))
            if not clean:
                problems.append(f"{name}: case {key} has no usable assertion")
                continue
            cases.append(
                EvalCase(
                    skill_name=name,
                    raw_id=case_id,
                    prompt=prompt,
                    expected_output=expected,
                    assertions=clean,
                    preferred_targets=_mentioned_skills(expected, catalogue, name),
                )
            )

    return EvalLoadResult(cases=cases, skills_without_evals=without_evals, problems=problems)


def select_cases(
    cases: list[EvalCase],
    scope: Optional[Sequence[str]] = None,
    max_cases: Optional[int] = None,
) -> list[EvalCase]:
    """Deterministically select the cases to run.

    Cases are grouped by skill and then interleaved round-robin so that a
    small '--max-cases' still covers many skills instead of saturating the
    first one.  The order is a pure function of the input, so two runs with
    the same arguments select the same cases.
    """
    selected = list(cases)
    if scope:
        wanted = {name.strip() for name in scope if name.strip()}
        unknown = sorted(wanted - {case.skill_name for case in cases})
        if unknown:
            raise HarnessError(
                "--skills names skills without eval cases: " + ", ".join(unknown)
            )
        selected = [case for case in selected if case.skill_name in wanted]
    by_skill: dict[str, list[EvalCase]] = {}
    for case in selected:
        by_skill.setdefault(case.skill_name, []).append(case)
    for bucket in by_skill.values():
        bucket.sort(key=lambda case: str(case.raw_id))
    ordered: list[EvalCase] = []
    buckets = [by_skill[name] for name in sorted(by_skill)]
    index = 0
    while any(index < len(bucket) for bucket in buckets):
        for bucket in buckets:
            if index < len(bucket):
                ordered.append(bucket[index])
        index += 1
    if max_cases is not None and max_cases >= 0:
        ordered = ordered[:max_cases]
    return ordered


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------


class Backend:
    """A pluggable text generator."""

    name = "base"
    is_stub = False

    def __init__(self, model: str) -> None:
        self.model = model

    def complete(
        self, prompt: str, system: Optional[str] = None, max_tokens: int = 1024
    ) -> str:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {"backend": self.name, "model": self.model, "is_stub": self.is_stub}


def _post_json(
    url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise BackendUnavailable(
            f"{url} returned HTTP {exc.code}: {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise BackendUnavailable(f"request to {url} failed: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise BackendUnavailable(f"{url} returned a body that is not JSON") from exc


class AnthropicBackend(Backend):
    """Anthropic Messages API over HTTPS."""

    name = "anthropic"

    def __init__(
        self,
        model: str,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 180,
    ) -> None:
        super().__init__(model)
        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise BackendUnavailable(
                "ANTHROPIC_API_KEY is not set. Export it before running the "
                "anthropic backend, or use --backend stub for an offline smoke run."
            )
        self._api_key = key
        self._base_url = base_url or "https://api.anthropic.com/v1/messages"
        self._timeout = timeout

    def complete(
        self, prompt: str, system: Optional[str] = None, max_tokens: int = 1024
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        body = _post_json(
            self._base_url,
            payload,
            {
                "content-type": "application/json",
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
            },
            self._timeout,
        )
        blocks = body.get("content") or []
        text = "".join(
            block.get("text", "") for block in blocks if isinstance(block, dict)
        )
        if not text.strip():
            raise BackendUnavailable("the Anthropic API returned an empty response")
        return text


class OpenAIBackend(Backend):
    """OpenAI Chat Completions API over HTTPS."""

    name = "openai"

    def __init__(
        self,
        model: str,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 180,
    ) -> None:
        super().__init__(model)
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise BackendUnavailable(
                "OPENAI_API_KEY is not set. Export it before running the openai "
                "backend, or use --backend stub for an offline smoke run."
            )
        self._api_key = key
        self._base_url = base_url or "https://api.openai.com/v1/chat/completions"
        self._timeout = timeout

    def complete(
        self, prompt: str, system: Optional[str] = None, max_tokens: int = 1024
    ) -> str:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        body = _post_json(
            self._base_url,
            {"model": self.model, "messages": messages, "max_tokens": max_tokens},
            {
                "content-type": "application/json",
                "authorization": f"Bearer {self._api_key}",
            },
            self._timeout,
        )
        choices = body.get("choices") or []
        if not choices:
            raise BackendUnavailable("the OpenAI API returned no choices")
        message = choices[0].get("message") or {}
        text = str(message.get("content") or "")
        if not text.strip():
            raise BackendUnavailable("the OpenAI API returned an empty response")
        return text


def default_cli_command() -> list[str]:
    """Return the first agent CLI found on PATH, or an empty list."""
    for candidate, args in (("claude", ["-p"]), ("codex", ["exec"])):
        if shutil.which(candidate):
            return [candidate, *args]
    return []


class CliBackend(Backend):
    """Drive an agent CLI that is installed on PATH.

    The CLI is called non-interactively with the prompt on the command line.
    Which host it is (Claude Code, Codex, ...) changes how the model behaves,
    so the resolved command is recorded in the report.
    """

    name = "cli"

    def __init__(
        self,
        model: str = "",
        command: Optional[Sequence[str]] = None,
        timeout: int = 900,
        cwd: Optional[Path] = None,
    ) -> None:
        super().__init__(model or "cli-agent")
        parts = list(command) if command else default_cli_command()
        if not parts:
            raise BackendUnavailable(
                "no agent CLI found on PATH. Install one (for example 'claude' "
                "or 'codex') or pass --cli-command, or use --backend stub for an "
                "offline smoke run."
            )
        executable = shutil.which(parts[0])
        if executable is None:
            raise BackendUnavailable(f"agent CLI {parts[0]!r} was not found on PATH")
        self.command = [executable, *parts[1:]]
        self.timeout = timeout
        self.cwd = cwd

    def complete(
        self, prompt: str, system: Optional[str] = None, max_tokens: int = 1024
    ) -> str:
        text = prompt if not system else f"{system}\n\n{prompt}"
        try:
            completed = subprocess.run(
                self.command + [text],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                cwd=str(self.cwd) if self.cwd else None,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackendUnavailable(
                f"agent CLI {self.command[0]} timed out after {self.timeout}s"
            ) from exc
        if completed.returncode != 0:
            detail = (completed.stderr or "").strip()[:300]
            raise BackendUnavailable(
                f"agent CLI {self.command[0]} exited with code {completed.returncode}: {detail}"
            )
        output = (completed.stdout or "").strip()
        if not output:
            raise BackendUnavailable(
                f"agent CLI {self.command[0]} returned no output"
            )
        return output

    def describe(self) -> dict[str, Any]:
        info = super().describe()
        info["command"] = self.command
        return info


def _tokens(text: str) -> set[str]:
    return {word for word in re.split(r"[^a-z0-9]+", text.lower()) if len(word) >= 3}


def _stub_overlap(request: str, name: str, description: str) -> int:
    """Deterministic keyword overlap used by the offline stub."""
    request_tokens = _tokens(request)
    score = 3 * len(request_tokens & _tokens(name))
    score += len(request_tokens & _tokens(description))
    return score


def _extract_installed_skills(prompt: str) -> list[tuple[str, str]]:
    lines: list[tuple[str, str]] = []
    inside = False
    for line in prompt.splitlines():
        if line.strip() == ROUTING_MARKER_SKILLS:
            inside = True
            continue
        if inside and line.startswith("### "):
            break
        if inside and line.startswith("- "):
            name, _, description = line[2:].partition(":")
            lines.append((name.strip(), description.strip()))
    return lines


def _extract_user_request(prompt: str) -> str:
    parts = prompt.split(ROUTING_MARKER_REQUEST, 1)
    if len(parts) < 2:
        return prompt
    body = parts[1]
    if ROUTING_MARKER_TASK in body:
        body = body.split(ROUTING_MARKER_TASK, 1)[0]
    return body.strip()


def _extract_between(text: str, start: str, end: str) -> str:
    if start not in text:
        return ""
    body = text.split(start, 1)[1]
    if end and end in body:
        body = body.split(end, 1)[0]
    return body.strip()


class StubBackend(Backend):
    """Deterministic offline backend.

    It exists so the harness can be exercised without a model, a key or a
    network.  Its answers come from keyword overlap, so **every number it
    produces is synthetic**.  Reports generated with this backend are
    labelled as a smoke run and are not a measurement of this repository.
    """

    name = "stub"
    is_stub = True

    def __init__(self, model: str = "stub-deterministic") -> None:
        super().__init__(model)

    def complete(
        self, prompt: str, system: Optional[str] = None, max_tokens: int = 1024
    ) -> str:
        if ROUTING_MARKER_REQUEST in prompt:
            return self._routing_answer(prompt)
        if JUDGE_MARKER_ASSERTION in prompt:
            return self._judge_answer(prompt)
        return self._agent_answer(prompt)

    def _routing_answer(self, prompt: str) -> str:
        request = _extract_user_request(prompt)
        best_name: Optional[str] = None
        best_score = 0
        for name, description in _extract_installed_skills(prompt):
            score = _stub_overlap(request, name, description)
            if score > best_score:
                best_name = name
                best_score = score
        if best_name is None or best_score < STUB_MIN_OVERLAP:
            best_name = None
        return json.dumps(
            {
                "skill": best_name,
                "reason": "stub keyword-overlap heuristic (no model was called)",
            }
        )

    def _judge_answer(self, prompt: str) -> str:
        assertion = _extract_between(prompt, JUDGE_MARKER_ASSERTION, JUDGE_MARKER_OUTPUT)
        output = _extract_between(prompt, JUDGE_MARKER_OUTPUT, JUDGE_MARKER_TASK)
        assertion_tokens = _tokens(assertion)
        if not assertion_tokens:
            passes = False
        else:
            output_tokens = _tokens(output)
            ratio = len(assertion_tokens & output_tokens) / len(assertion_tokens)
            passes = ratio >= 0.6
        return json.dumps(
            {
                "passes": passes,
                "reason": "stub keyword-overlap judge (no model was called)",
            }
        )

    def _agent_answer(self, prompt: str) -> str:
        echo = " ".join(prompt.split())[:240]
        return (
            "STUB OUTPUT - deterministic placeholder, no model was called.\n"
            f"Prompt echo: {echo}"
        )


def build_backend(
    name: str,
    model: Optional[str] = None,
    cli_command: Optional[Sequence[str]] = None,
    timeout: int = 180,
) -> Backend:
    """Instantiate a backend by name."""
    if name == "stub":
        return StubBackend(model or "stub-deterministic")
    if name == "anthropic":
        return AnthropicBackend(
            model or os.environ.get("ANTHROPIC_MODEL") or "claude-sonnet-4-5",
            timeout=timeout,
        )
    if name == "openai":
        return OpenAIBackend(
            model or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini",
            timeout=timeout,
        )
    if name == "cli":
        command = list(cli_command) if cli_command else None
        return CliBackend(model or "", command=command, timeout=max(timeout, 900))
    raise HarnessError(f"unknown backend {name!r}")


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


class ResponseCache:
    """JSONL response cache.

    One JSON object per line, keyed by a hash of (backend, model, kind,
    request).  Re-running the same evaluation is free, and the file doubles
    as an audit trail of what was actually answered.
    """

    def __init__(self, path: Optional[Path]) -> None:
        self.path = path
        self.hits = 0
        self.misses = 0
        self._entries: dict[str, dict[str, Any]] = {}
        if path is not None and path.is_file():
            try:
                raw = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                raw = ""
            for line in raw.splitlines():
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = record.get("key")
                if isinstance(key, str):
                    self._entries[key] = record

    @staticmethod
    def make_key(*parts: str) -> str:
        digest = hashlib.sha256()
        for part in parts:
            digest.update(part.encode("utf-8"))
            digest.update(b"\x00")
        return digest.hexdigest()

    def get(self, key: str) -> Optional[str]:
        record = self._entries.get(key)
        if record is None:
            self.misses += 1
            return None
        response = record.get("response")
        if not isinstance(response, str):
            self.misses += 1
            return None
        self.hits += 1
        return response

    def put(self, key: str, record: dict[str, Any]) -> None:
        self._entries[key] = record
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def stats(self) -> dict[str, Any]:
        return {
            "path": str(self.path) if self.path else None,
            "hits": self.hits,
            "misses": self.misses,
        }


# ---------------------------------------------------------------------------
# Routing mode
# ---------------------------------------------------------------------------


def build_routing_prompt(catalogue: dict[str, SkillInfo], request: str) -> str:
    """The prompt that asks a model to pick one skill (or none)."""
    lines = [ROUTING_MARKER_SKILLS]
    for name in sorted(catalogue):
        lines.append(f"- {name}: {catalogue[name].description}")
    lines.append("")
    lines.append(ROUTING_MARKER_REQUEST)
    lines.append(request.strip())
    lines.append("")
    lines.append(ROUTING_MARKER_TASK)
    lines.append(
        "Pick the single installed skill that should handle the request. "
        'Reply with JSON only: {"skill": "<skill-name or null>", '
        '"reason": "<one sentence>"}'
    )
    return "\n".join(lines)


def parse_routing_answer(text: str, valid_names: set[str]) -> tuple[Optional[str], bool, str]:
    """Extract the chosen skill from a model reply.

    Returns '(selected, extracted, note)'.  'extracted' is False when no
    selection could be recovered at all; the case then counts as an
    abstention and is reported as a format failure.
    """
    candidate = text.strip()
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start != -1 and end > start:
        try:
            payload = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and "skill" in payload:
            value = payload.get("skill")
            if value is None:
                return None, True, "model selected no skill"
            if not isinstance(value, str):
                return None, True, "model returned a non-string skill field"
            value = value.strip()
            if value.lower() in ("none", "null", ""):
                return None, True, "model selected no skill"
            if value not in valid_names:
                return value, True, f"model named a skill that is not installed: {value}"
            return value, True, ""

    match = re.search(r'"skill"\s*:\s*"([^"]+)"', candidate)
    if match:
        value = match.group(1).strip()
        if value not in valid_names:
            return value, True, f"model named a skill that is not installed: {value}"
        return value, True, "reply was not valid JSON; skill recovered by pattern"

    for name in sorted(valid_names):
        if re.search(
            r"(?<![A-Za-z0-9-])" + re.escape(name) + r"(?![A-Za-z0-9-])", candidate
        ):
            return name, True, "reply was not valid JSON; skill recovered by name match"

    return None, False, "no skill selection could be parsed from the reply"


@dataclass
class RoutingResult:
    case_id: str
    skill_name: str
    selected: Optional[str]
    extracted: bool
    note: str
    reason: str
    cached: bool


def score_routing(
    cases: list[EvalCase], results: list[RoutingResult]
) -> dict[str, Any]:
    """Score routing decisions and build the confusion table.

    The true label of a case is the skill that should handle it: the owning
    skill for a positive case and - when the near-miss case names exactly one
    sibling skill in its 'expected_output' - that sibling.  Near-miss cases
    that do not name a sibling are *ambiguous*: they only say "not the owner",
    so they count towards the overall accuracy but not towards per-skill
    precision or recall.
    """
    by_case = {result.case_id: result for result in results}
    scored: list[dict[str, Any]] = []
    per_skill: dict[str, dict[str, Any]] = {}
    confusion: dict[tuple[str, str], dict[str, Any]] = {}

    def slot(name: str) -> dict[str, Any]:
        return per_skill.setdefault(
            name,
            {
                "skill": name,
                "positives": 0,
                "negatives": 0,
                "true_positives": 0,
                "false_positives": 0,
                "false_negatives": 0,
                "false_triggers": 0,
                "stolen_cases": 0,
            },
        )

    for case in cases:
        result = by_case.get(case.case_id)
        if result is None:
            continue
        selected = result.selected
        owner = case.skill_name
        slot(owner)
        label: Optional[str] = None
        definite = False
        if case.wants_skill:
            label = owner
            definite = True
            slot(owner)["positives"] += 1
        elif case.forbids_skill:
            slot(owner)["negatives"] += 1
            targets = [name for name in case.preferred_targets if name != owner]
            if len(targets) == 1:
                label = targets[0]
                definite = True

        correct: Optional[bool] = None
        strict_correct = False
        if case.wants_skill:
            correct = selected == owner
            strict_correct = correct
            if correct:
                slot(owner)["true_positives"] += 1
            else:
                slot(owner)["false_negatives"] += 1
                if selected is not None:
                    slot(selected)["false_positives"] += 1
        elif case.forbids_skill:
            correct = selected != owner
            if selected == owner:
                slot(owner)["false_positives"] += 1
                slot(owner)["false_triggers"] += 1
            if definite and label is not None:
                if selected == label:
                    strict_correct = True
                    slot(label)["true_positives"] += 1
                else:
                    strict_correct = False
                    slot(label)["false_negatives"] += 1
                    if selected is not None and selected != owner:
                        slot(selected)["false_positives"] += 1
            else:
                strict_correct = correct

        if selected is not None and selected != label:
            slot(selected)["stolen_cases"] += 1

        if selected != label:
            key = (label or owner, selected or "(none)")
            entry = confusion.setdefault(
                key,
                {
                    "from": label or owner,
                    "to": selected or "(none)",
                    "count": 0,
                    "definite": definite,
                    "kind": "label_mismatch" if definite else "ambiguous_mismatch",
                },
            )
            entry["count"] += 1
            entry["definite"] = entry["definite"] and definite

        scored.append(
            {
                "case_id": case.case_id,
                "skill": owner,
                "expected_label": label,
                "label_definite": definite,
                "selected": selected,
                "correct": correct,
                "strict_correct": strict_correct,
                "extracted": result.extracted,
                "note": result.note,
                "cached": result.cached,
            }
        )

    gradeable = [row for row in scored if row["correct"] is not None]
    strict_rows = [row for row in gradeable if row["label_definite"]]
    correct_count = sum(1 for row in gradeable if row["correct"])
    strict_count = sum(1 for row in strict_rows if row["strict_correct"])
    abstentions = sum(1 for row in gradeable if row["selected"] is None)
    never_invoked = sum(
        1
        for row in gradeable
        if row["selected"] is None and row["expected_label"] == row["skill"]
    )

    for stats in per_skill.values():
        tp = stats["true_positives"]
        fp = stats["false_positives"]
        fn = stats["false_negatives"]
        stats["precision"] = (tp / (tp + fp)) if (tp + fp) else None
        stats["recall"] = (tp / (tp + fn)) if (tp + fn) else None
        precision = stats["precision"]
        recall = stats["recall"]
        stats["f1"] = (
            (2 * precision * recall / (precision + recall))
            if precision and recall
            else None
        )

    confusion_rows = sorted(
        confusion.values(), key=lambda row: (-row["count"], row["from"], row["to"])
    )
    return {
        "cases_scored": len(gradeable),
        "cases_skipped": len(scored) - len(gradeable),
        "correct": correct_count,
        "accuracy": (correct_count / len(gradeable)) if gradeable else None,
        "strict_accuracy": (strict_count / len(strict_rows)) if strict_rows else None,
        "strict_cases": len(strict_rows),
        "abstentions": abstentions,
        "abstention_rate": (abstentions / len(gradeable)) if gradeable else None,
        "never_invoked_positive_cases": never_invoked,
        "parse_failures": sum(1 for row in scored if not row["extracted"]),
        "per_skill": [per_skill[name] for name in sorted(per_skill)],
        "confusion": confusion_rows,
        "cases": scored,
    }


# ---------------------------------------------------------------------------
# Task mode
# ---------------------------------------------------------------------------


@dataclass
class TaskOutcome:
    case_id: str
    skill_name: str
    condition: str
    passed: bool
    gradeable: bool
    details: list[dict[str, Any]]
    output: str = ""
    error: Optional[str] = None


def build_task_system(skill: Optional[SkillInfo], include_references: bool = False) -> str:
    """System prompt for the with-skill / without-skill conditions.

    The api backends cannot mount a directory, so the skill's SKILL.md is
    placed in the system prompt instead.  That is a proxy for a mounted
    skill, and the report labels it as such.
    """
    if skill is None:
        return TASK_SYSTEM
    parts = [TASK_SYSTEM, "", f"## Installed skill: {skill.name}", ""]
    body = read_skill_body(skill.path / "SKILL.md").strip()
    parts.append(body[:MAX_SKILL_CHARS])
    if include_references:
        references_dir = skill.path / "references"
        if references_dir.is_dir():
            for reference in sorted(references_dir.glob("*.md"))[:MAX_REFERENCES]:
                try:
                    text = reference.read_text(encoding="utf-8").strip()
                except (OSError, UnicodeDecodeError):
                    continue
                parts.append("")
                parts.append(f"### Reference: {reference.name}")
                parts.append(text[:MAX_REFERENCE_CHARS])
    return "\n".join(parts)


def build_judge_prompt(assertion: str, output: str) -> str:
    return "\n".join(
        [
            JUDGE_MARKER_ASSERTION,
            assertion.strip(),
            "",
            JUDGE_MARKER_OUTPUT,
            output.strip()[:20000],
            "",
            JUDGE_MARKER_TASK,
            "Decide whether the candidate output satisfies the assertion. "
            'Reply with JSON only: {"passes": true|false, "reason": "<one sentence>"}',
        ]
    )


def parse_judge_answer(text: str) -> tuple[bool, str]:
    """Read a judge's verdict; an unreadable verdict counts as a failure."""
    candidate = text.strip()
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start != -1 and end > start:
        try:
            payload = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            passes = payload.get("passes")
            reason = str(payload.get("reason") or "")
            if isinstance(passes, bool):
                return passes, reason
            if isinstance(passes, str) and passes.lower() in ("true", "yes"):
                return True, reason
            if isinstance(passes, str) and passes.lower() in ("false", "no"):
                return False, reason
    match = re.search(r'"passes"\s*:\s*(true|false)', candidate, re.IGNORECASE)
    if match:
        return match.group(1).lower() == "true", ""
    return False, "judge reply could not be parsed"


def score_task(
    cases: list[EvalCase],
    with_outcomes: list[TaskOutcome],
    without_outcomes: list[TaskOutcome],
) -> dict[str, Any]:
    """Paired scoring: with-skill vs without-skill, and the lift."""
    with_by_case = {outcome.case_id: outcome for outcome in with_outcomes}
    without_by_case = {outcome.case_id: outcome for outcome in without_outcomes}
    rows: list[dict[str, Any]] = []
    gradeable = 0
    with_pass = 0
    without_pass = 0
    improved = 0
    regressed = 0
    unchanged = 0

    for case in cases:
        with_outcome = with_by_case.get(case.case_id)
        without_outcome = without_by_case.get(case.case_id)
        if with_outcome is None or without_outcome is None:
            continue
        if not with_outcome.gradeable or not without_outcome.gradeable:
            rows.append(
                {
                    "case_id": case.case_id,
                    "skill": case.skill_name,
                    "gradeable": False,
                    "with_pass": None,
                    "without_pass": None,
                    "lift": None,
                    "note": "case has no behavior / output_contains assertion",
                }
            )
            continue
        gradeable += 1
        if with_outcome.passed:
            with_pass += 1
        if without_outcome.passed:
            without_pass += 1
        if with_outcome.passed and not without_outcome.passed:
            improved += 1
        elif without_outcome.passed and not with_outcome.passed:
            regressed += 1
        else:
            unchanged += 1
        rows.append(
            {
                "case_id": case.case_id,
                "skill": case.skill_name,
                "gradeable": True,
                "with_pass": with_outcome.passed,
                "without_pass": without_outcome.passed,
                "lift": 1 if with_outcome.passed else -1 if not without_outcome.passed else 0,
                "with_details": with_outcome.details,
                "without_details": without_outcome.details,
                "error": with_outcome.error or without_outcome.error,
            }
        )

    with_rate = (with_pass / gradeable) if gradeable else None
    without_rate = (without_pass / gradeable) if gradeable else None
    lift = None
    if with_rate is not None and without_rate is not None:
        lift = with_rate - without_rate
    return {
        "gradeable_cases": gradeable,
        "skipped_cases": len(rows) - gradeable,
        "with_pass": with_pass,
        "without_pass": without_pass,
        "with_pass_rate": with_rate,
        "without_pass_rate": without_rate,
        "lift": lift,
        "improved": improved,
        "regressed": regressed,
        "unchanged": unchanged,
        "cases": rows,
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def utc_timestamp() -> str:
    return (
        datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )


def _relative_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except (ValueError, OSError):
        return str(path)


def _format_number(value: Optional[float], digits: int = 3) -> str:
    if value is None:
        return "n/a"
    return "{:.{}f}".format(value, digits)


def _format_percent(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def render_markdown(report: dict[str, Any]) -> str:
    """Render the human-readable summary of a report."""
    lines: list[str] = []
    backend = report.get("backend", "?")
    model = report.get("model", "?")
    is_stub = bool(report.get("is_stub"))
    mode = report.get("mode", "?")

    lines.append(f"# Skill Lift report - {mode}")
    lines.append("")
    if is_stub:
        lines.append(
            "> **STUB SMOKE RUN.** The 'stub' backend is a deterministic offline "
            "placeholder; no model was called. The numbers below are synthetic. "
            "They prove that the harness runs end to end and they are **not** a "
            "measurement of this repository's skills."
        )
    else:
        lines.append(
            "> Measured with the '{}' backend{}.".format(
                backend, f" ('{model}')" if model else ""
            )
        )
    lines.append("")

    lines.append("| Field | Value |")
    lines.append("|---|---|")
    lines.append("| Generated | {} |".format(report.get("timestamp", "?")))
    lines.append(f"| Backend | {backend} |")
    lines.append(f"| Model | {model} |")
    lines.append(f"| Mode | {mode} |")
    lines.append("| Seed | {} |".format(report.get("seed", "?")))
    lines.append("| Skills in catalogue | {} |".format(report.get("catalogue_size", "?")))
    lines.append("| Skills installed | {} |".format(report.get("installed_count", "?")))
    lines.append("| Skills in scope | {} |".format(report.get("scope_count", "?")))
    lines.append("| Cases run | {} |".format(report.get("cases_run", "?")))
    cache = report.get("cache") or {}
    lines.append(
        "| Cache | {} (hits {}, misses {}) |".format(
            cache.get("path") or "disabled", cache.get("hits", 0), cache.get("misses", 0)
        )
    )
    lines.append("")

    routing = report.get("routing")
    if routing:
        lines.append("## Routing accuracy")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("|---|---|")
        lines.append("| Gradeable cases | {} |".format(routing.get("cases_scored", 0)))
        lines.append(
            "| Correct routing decisions | {} ({}) |".format(
                routing.get("correct", 0), _format_percent(routing.get("accuracy"))
            )
        )
        lines.append(
            "| Strict accuracy (near-miss routed to the named sibling) | {} over {} cases |".format(
                _format_percent(routing.get("strict_accuracy")), routing.get("strict_cases", 0)
            )
        )
        lines.append(
            "| Abstention rate (no skill selected) | {} |".format(
                _format_percent(routing.get("abstention_rate"))
            )
        )
        lines.append(
            "| Positive cases with no skill invoked | {} |".format(
                routing.get("never_invoked_positive_cases", 0)
            )
        )
        lines.append(
            "| Replies with no parsable selection | {} |".format(
                routing.get("parse_failures", 0)
            )
        )
        lines.append("")
        lines.append("### Per-skill precision and recall")
        lines.append("")
        lines.append(
            "| Skill | Positives | Negatives | TP | FP | FN | Precision | Recall | False triggers |"
        )
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for row in routing.get("per_skill", []):
            lines.append(
                "| {skill} | {positives} | {negatives} | {tp} | {fp} | {fn} | {precision} | "
                "{recall} | {false_triggers} |".format(
                    skill=row.get("skill"),
                    positives=row.get("positives", 0),
                    negatives=row.get("negatives", 0),
                    tp=row.get("true_positives", 0),
                    fp=row.get("false_positives", 0),
                    fn=row.get("false_negatives", 0),
                    precision=_format_number(row.get("precision")),
                    recall=_format_number(row.get("recall")),
                    false_triggers=row.get("false_triggers", 0),
                )
            )
        lines.append("")
        lines.append("### Confusion pairs")
        lines.append("")
        confusion = routing.get("confusion") or []
        if not confusion:
            lines.append("No confusion recorded.")
        else:
            lines.append("| From | To | Count | Definite label |")
            lines.append("|---|---|---|---|")
            for row in confusion:
                lines.append(
                    "| {} | {} | {} | {} |".format(
                        row.get("from"),
                        row.get("to"),
                        row.get("count"),
                        "yes" if row.get("definite") else "no",
                    )
                )
        lines.append("")

    task = report.get("task")
    if task:
        lines.append("## Paired task runs")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("|---|---|")
        lines.append("| Gradeable cases | {} |".format(task.get("gradeable_cases", 0)))
        lines.append(
            "| Pass rate with skill | {} ({}/{}) |".format(
                _format_percent(task.get("with_pass_rate")),
                task.get("with_pass", 0),
                task.get("gradeable_cases", 0),
            )
        )
        lines.append(
            "| Pass rate without skill | {} ({}/{}) |".format(
                _format_percent(task.get("without_pass_rate")),
                task.get("without_pass", 0),
                task.get("gradeable_cases", 0),
            )
        )
        lift = task.get("lift")
        lift_text = "n/a" if lift is None else f"{lift * 100:+.1f} pp"
        if is_stub:
            lift_text += " (synthetic - not a measurement)"
        lines.append(f"| Lift (with - without) | {lift_text} |")
        lines.append("| Improved with skill | {} |".format(task.get("improved", 0)))
        lines.append("| Regressed with skill | {} |".format(task.get("regressed", 0)))
        lines.append("| Unchanged | {} |".format(task.get("unchanged", 0)))
        lines.append("")
        lines.append("| Case | Skill | With skill | Without skill |")
        lines.append("|---|---|---|---|")
        for row in task.get("cases", []):
            if not row.get("gradeable"):
                continue
            lines.append(
                "| {} | {} | {} | {} |".format(
                    row.get("case_id"),
                    row.get("skill"),
                    "PASS" if row.get("with_pass") else "FAIL",
                    "PASS" if row.get("without_pass") else "FAIL",
                )
            )
        lines.append("")

    thresholds = report.get("thresholds") or {}
    lines.append("## Thresholds")
    lines.append("")
    lines.append("| Threshold | Value | Result |")
    lines.append("|---|---|---|")
    for name, key in (
        ("min routing accuracy", "min_routing_accuracy"),
        ("min lift", "min_lift"),
    ):
        value = thresholds.get(key)
        verdict = thresholds.get(f"{key}_verdict") or "not applied"
        lines.append("| {} | {} | {} |".format(name, value if value is not None else "not set", verdict))
    lines.append("")
    if thresholds.get("note"):
        lines.append(thresholds["note"])
        lines.append("")

    if report.get("case_ids"):
        lines.append("## Cases in this report")
        lines.append("")
        lines.append(", ".join(f"{TICK}{case_id}{TICK}" for case_id in report["case_ids"]))
        lines.append("")
    return "\n".join(lines)


def evaluate_thresholds(
    report: dict[str, Any],
    min_routing_accuracy: Optional[float] = None,
    min_lift: Optional[float] = None,
) -> list[str]:
    """Return the threshold violations of a report (empty list means pass)."""
    violations: list[str] = []
    if min_routing_accuracy is not None:
        value = (report.get("routing") or {}).get("accuracy")
        if value is None:
            violations.append(
                "routing accuracy was not measured (no gradeable routing case), "
                f"cannot check it against {min_routing_accuracy}"
            )
        elif value < min_routing_accuracy:
            violations.append(
                f"routing accuracy {value:.3f} is below the threshold {min_routing_accuracy:.3f}"
            )
    if min_lift is not None:
        value = (report.get("task") or {}).get("lift")
        if value is None:
            violations.append(
                "skill lift was not measured (no gradeable task case), "
                f"cannot check it against {min_lift}"
            )
        elif value < min_lift:
            violations.append(
                f"skill lift {value:.3f} is below the threshold {min_lift:.3f}"
            )
    return violations


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


class Runner:
    """Runs the evaluation with a backend and a cache."""

    def __init__(
        self,
        backend: Backend,
        cache: ResponseCache,
        judge_backend: Optional[Backend] = None,
        seed: int = DEFAULT_SEED,
        include_references: bool = False,
        skill_mount_dir: str = ".claude/skills",
    ) -> None:
        self.backend = backend
        self.cache = cache
        self.judge_backend = judge_backend or backend
        self.seed = seed
        self.include_references = include_references
        self.skill_mount_dir = skill_mount_dir

    def _cached_call(
        self,
        backend: Backend,
        kind: str,
        case_id: str,
        prompt: str,
        system: Optional[str],
        producer: Callable[[], str],
    ) -> tuple[str, bool]:
        """Return '(response, came_from_cache)' for one model call."""
        request_hash = hashlib.sha256(
            ((system or "") + "\x00" + prompt).encode("utf-8")
        ).hexdigest()
        key = ResponseCache.make_key(backend.name, backend.model, kind, request_hash)
        cached = self.cache.get(key)
        if cached is not None:
            return cached, True
        response = producer()
        self.cache.put(
            key,
            {
                "key": key,
                "backend": backend.name,
                "model": backend.model,
                "kind": kind,
                "case_id": case_id,
                "request_sha256": request_hash,
                "response": response,
                "timestamp": utc_timestamp(),
            },
        )
        return response, False

    def run_routing(
        self, cases: list[EvalCase], catalogue: dict[str, SkillInfo]
    ) -> list[RoutingResult]:
        valid = set(catalogue)
        results: list[RoutingResult] = []
        for case in cases:
            prompt = build_routing_prompt(catalogue, case.prompt)
            response, cached = self._cached_call(
                self.backend,
                "routing",
                case.case_id,
                prompt,
                ROUTING_SYSTEM,
                lambda prompt=prompt: self.backend.complete(prompt, system=ROUTING_SYSTEM),
            )
            selected, extracted, note = parse_routing_answer(response, valid)
            reason = ""
            if selected is not None:
                match = re.search(r'"reason"\s*:\s*"([^"]*)"', response)
                reason = match.group(1) if match else ""
            results.append(
                RoutingResult(
                    case_id=case.case_id,
                    skill_name=case.skill_name,
                    selected=selected,
                    extracted=extracted,
                    note=note,
                    reason=reason,
                    cached=cached,
                )
            )
        return results

    def _agent_run(self, case: EvalCase, skill: Optional[SkillInfo]) -> tuple[str, bool]:
        """One agent run, with or without the skill."""
        if isinstance(self.backend, CliBackend):
            return self._cli_agent_run(case, skill)
        system = build_task_system(skill, self.include_references)
        return self._cached_call(
            self.backend,
            "task" if skill is not None else "task-baseline",
            case.case_id,
            case.prompt,
            system,
            lambda: self.backend.complete(case.prompt, system=system),
        )

    def _cli_agent_run(self, case: EvalCase, skill: Optional[SkillInfo]) -> tuple[str, bool]:
        """Mount the skill into a working directory and run the agent CLI there.

        The baseline runs in an empty directory so that the repository's own
        skills directory cannot leak into the without-skill condition.
        """
        backend = self.backend
        assert isinstance(backend, CliBackend)
        with tempfile.TemporaryDirectory(prefix="skill-lift-") as workspace:
            root = Path(workspace)
            if skill is not None:
                mount = root / self.skill_mount_dir / skill.name
                mount.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(skill.path, mount)
            system = "{}\n[mounted skill: {}]".format(TASK_SYSTEM, skill.name if skill else "none")
            runner = CliBackend(
                model=backend.model,
                command=list(backend.command),
                timeout=backend.timeout,
                cwd=root,
            )
            return self._cached_call(
                backend,
                "task" if skill is not None else "task-baseline",
                case.case_id,
                case.prompt,
                system,
                lambda: runner.complete(case.prompt, system=TASK_SYSTEM),
            )

    def grade(self, case: EvalCase, output: str, condition: str) -> TaskOutcome:
        """Grade one agent output against the case's behaviour assertions."""
        details: list[dict[str, Any]] = []
        passed = True
        error: Optional[str] = None
        gradeable = False
        for assertion in case.assertions:
            kind = assertion.get("type")
            value = assertion.get("value")
            if kind == "output_contains":
                gradeable = True
                needles = value if isinstance(value, list) else [value]
                needles = [str(needle) for needle in needles if needle is not None]
                missing = [needle for needle in needles if needle.lower() not in output.lower()]
                ok = bool(needles) and not missing
                details.append(
                    {
                        "type": kind,
                        "value": value,
                        "passed": ok,
                        "note": "missing: " + ", ".join(missing) if missing else "",
                    }
                )
                passed = passed and ok
            elif kind == "behavior":
                gradeable = True
                assertion_text = str(value or "")
                prompt = build_judge_prompt(assertion_text, output)
                try:
                    reply, _cached = self._cached_call(
                        self.judge_backend,
                        "judge",
                        case.case_id,
                        prompt,
                        None,
                        lambda prompt=prompt: self.judge_backend.complete(prompt),
                    )
                    verdict, reason = parse_judge_answer(reply)
                except BackendUnavailable as exc:
                    verdict = False
                    reason = f"judge unavailable: {exc}"
                    error = str(exc)
                details.append(
                    {
                        "type": kind,
                        "value": assertion_text,
                        "passed": verdict,
                        "note": reason,
                    }
                )
                passed = passed and verdict
        return TaskOutcome(
            case_id=case.case_id,
            skill_name=case.skill_name,
            condition=condition,
            passed=passed and gradeable,
            gradeable=gradeable,
            details=details,
            output=output,
            error=error,
        )

    def run_task(
        self, cases: list[EvalCase], catalogue: dict[str, SkillInfo]
    ) -> tuple[list[TaskOutcome], list[TaskOutcome], list[str]]:
        with_outcomes: list[TaskOutcome] = []
        without_outcomes: list[TaskOutcome] = []
        errors: list[str] = []
        for case in cases:
            skill = catalogue.get(case.skill_name)
            if skill is None:
                errors.append(
                    f"{case.case_id}: skill {case.skill_name!r} is not installed, the with-skill condition "
                    "cannot be run"
                )
                continue
            with_output, _ = self._agent_run(case, skill)
            without_output, _ = self._agent_run(case, None)
            with_outcomes.append(self.grade(case, with_output, "with-skill"))
            without_outcomes.append(self.grade(case, without_output, "without-skill"))
        return with_outcomes, without_outcomes, errors


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eval_skill_lift.py",
        description=(
            "Measure Skill Lift: the paired with-skill / without-skill "
            "difference of this repository's eval cases."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=("routing", "task"),
        default="routing",
        help="routing: which skill the model would load (cheap). "
        "task: paired with-skill / without-skill runs (expensive).",
    )
    parser.add_argument(
        "--backend",
        choices=("anthropic", "openai", "cli", "stub"),
        default="stub",
        help="model backend. Only anthropic/openai/cli touch the network.",
    )
    parser.add_argument("--model", help="model name passed to the backend")
    parser.add_argument(
        "--cli-command", help="agent CLI to shell out to, for example 'claude -p'"
    )
    parser.add_argument(
        "--skills",
        help="comma-separated skills whose eval cases are run (default: all)",
    )
    parser.add_argument(
        "--installed",
        help="comma-separated skills that are treated as installed; the model "
        "only sees these (default: all)",
    )
    parser.add_argument("--max-cases", type=int, help="run at most this many cases")
    parser.add_argument(
        "--skills-dir", default=str(DEFAULT_SKILLS_DIR), help="skill package directory"
    )
    parser.add_argument(
        "--cache",
        default=str(DEFAULT_CACHE_PATH),
        help="JSONL response cache file (default: %(default)s)",
    )
    parser.add_argument(
        "--no-cache", action="store_true", help="do not read or write the cache"
    )
    parser.add_argument("--output", help="write the JSON report to this path")
    parser.add_argument(
        "--report", help="regenerate the Markdown summary from a saved JSON report"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate the eval files and print the plan without calling a model",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="random seed")
    parser.add_argument(
        "--timeout", type=int, default=180, help="per-request timeout in seconds"
    )
    parser.add_argument(
        "--min-routing-accuracy",
        type=float,
        help="exit non-zero when the routing accuracy is below this value",
    )
    parser.add_argument(
        "--min-lift", type=float, help="exit non-zero when the skill lift is below this value"
    )
    parser.add_argument(
        "--enforce-thresholds",
        action="store_true",
        help="enforce the thresholds even for the stub backend (off by default: "
        "a synthetic number must not turn a CI badge green)",
    )
    parser.add_argument(
        "--judge-backend",
        help="backend used to grade behavior assertions (default: same as --backend)",
    )
    parser.add_argument(
        "--include-references",
        action="store_true",
        help="in task mode, inline the skill's references/*.md as well",
    )
    parser.add_argument(
        "--skill-mount-dir",
        default=".claude/skills",
        help="where the cli backend mounts a skill inside its working directory",
    )
    parser.add_argument("--json", action="store_true", help="print the JSON report to stdout")
    return parser


def _split_list(value: Optional[str]) -> Optional[list[str]]:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def _plan(
    args: argparse.Namespace,
    catalogue: dict[str, SkillInfo],
    installed: dict[str, SkillInfo],
    cases: list[EvalCase],
    load_result: EvalLoadResult,
) -> str:
    calls_per_case = 1 if args.mode == "routing" else 3
    driver = (
        "routing mode issues 1 short request per case; the skill catalogue is "
        "repeated in every request, so catalogue size is the main token driver"
        if args.mode == "routing"
        else "task mode issues 3 requests per case (2 agent runs + 1 judge); the "
        "with-skill condition also carries the SKILL.md body, which dominates cost"
    )
    lines = [
        "Skill Lift plan (no model was called)",
        f"  Skills directory      : {_relative_path(Path(args.skills_dir))}",
        f"  Skills in catalogue   : {len(catalogue)}",
        "  Skills installed      : {}{}".format(
            len(installed), "" if len(installed) == len(catalogue) else " (subset)"
        ),
        f"  Skills in scope       : {len({case.skill_name for case in cases})}",
        f"  Eval files parsed     : {len({case.skill_name for case in cases})}",
        f"  Skills without evals  : {len(load_result.skills_without_evals)}",
        f"  Cases selected        : {len(cases)}",
        f"  Mode                  : {args.mode}",
        f"  Backend               : {args.backend}",
        f"  Model calls planned   : {len(cases) * calls_per_case} ({calls_per_case} per case)",
        "  Cache                 : {}".format("disabled" if args.no_cache else args.cache),
        f"  Cost driver           : {driver}",
    ]
    if args.mode == "task":
        lines.append(
            "  Note                  : task mode needs an agent harness and a model "
            "budget; it is not a CI-friendly check"
        )
    lines.append("  Network access        : none (no request was sent)")
    return "\n".join(lines)


def _report_from_report_mode(path: str) -> int:
    report_path = Path(path)
    if not report_path.is_file():
        print(f"report not found: {report_path}", file=sys.stderr)
        return EXIT_CONFIG
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        print(f"cannot read report {report_path}: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    print(render_markdown(report))
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.report:
        return _report_from_report_mode(args.report)

    skills_dir = Path(args.skills_dir)
    try:
        catalogue = build_catalogue(skills_dir)
        installed = select_installed(catalogue, _split_list(args.installed))
        load_result = load_eval_cases(skills_dir, catalogue)
        cases = select_cases(load_result.cases, _split_list(args.skills), args.max_cases)
    except HarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    if load_result.problems:
        print("error: eval files did not validate:", file=sys.stderr)
        for problem in load_result.problems:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_CONFIG

    if args.dry_run:
        print(_plan(args, catalogue, installed, cases, load_result))
        return EXIT_OK

    if not cases:
        print("error: no eval cases selected", file=sys.stderr)
        return EXIT_CONFIG

    cache_path = None if args.no_cache else Path(args.cache)
    cache = ResponseCache(cache_path)

    try:
        backend = build_backend(
            args.backend,
            model=args.model,
            cli_command=shlex.split(args.cli_command) if args.cli_command else None,
            timeout=args.timeout,
        )
        judge_backend = backend
        if args.judge_backend and args.judge_backend != args.backend:
            judge_backend = build_backend(
                args.judge_backend,
                model=args.model,
                cli_command=shlex.split(args.cli_command) if args.cli_command else None,
                timeout=args.timeout,
            )
    except HarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    runner = Runner(
        backend,
        cache,
        judge_backend=judge_backend,
        seed=args.seed,
        include_references=args.include_references,
        skill_mount_dir=args.skill_mount_dir,
    )

    report: dict[str, Any] = {
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "mode": args.mode,
        "backend": backend.name,
        "model": backend.model,
        "is_stub": backend.is_stub,
        "timestamp": utc_timestamp(),
        "seed": args.seed,
        "skills_dir": _relative_path(skills_dir),
        "catalogue_size": len(catalogue),
        "installed_count": len(installed),
        "installed_skills": sorted(installed),
        "scope_count": len({case.skill_name for case in cases}),
        "scope_skills": sorted({case.skill_name for case in cases}),
        "skills_without_evals": load_result.skills_without_evals,
        "cases_run": len(cases),
        "case_ids": [case.case_id for case in cases],
        "backend_detail": backend.describe(),
    }

    harness_errors: list[str] = []
    try:
        if args.mode == "routing":
            results = runner.run_routing(cases, installed)
            report["routing"] = score_routing(cases, results)
        else:
            with_outcomes, without_outcomes, errors = runner.run_task(cases, installed)
            harness_errors.extend(errors)
            report["task"] = score_task(cases, with_outcomes, without_outcomes)
            judge_errors = [
                outcome.error
                for outcome in with_outcomes + without_outcomes
                if outcome.error
            ]
            harness_errors.extend(sorted(set(judge_errors)))
    except BackendUnavailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    # The cache statistics are only meaningful once the run is over.
    report["cache"] = cache.stats()

    thresholds: dict[str, Any] = {
        "min_routing_accuracy": args.min_routing_accuracy,
        "min_lift": args.min_lift,
        "enforced": True,
    }
    violations = evaluate_thresholds(report, args.min_routing_accuracy, args.min_lift)
    if backend.is_stub and not args.enforce_thresholds:
        thresholds["enforced"] = False
        thresholds["note"] = (
            "Thresholds were **not** enforced: the stub backend produces synthetic "
            "numbers, and a badge that checks a synthetic number would verify "
            "nothing. Use --enforce-thresholds if you really want that."
        )
        violations = []
    elif violations:
        thresholds["note"] = "Thresholds failed: " + "; ".join(violations)
    report["thresholds"] = thresholds

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report))

    if harness_errors:
        print("error: the harness could not complete every case:", file=sys.stderr)
        for message in harness_errors:
            print(f"  - {message}", file=sys.stderr)
        return EXIT_HARNESS
    if violations:
        print("error: threshold check failed:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return EXIT_THRESHOLD
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
