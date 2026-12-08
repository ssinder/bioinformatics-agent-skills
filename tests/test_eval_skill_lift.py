"""Tests for the Skill Lift evaluation harness.

The harness is the machinery that measures Skill Lift, so the tests are about
the machinery: it must load the real eval files, score routing decisions
honestly, do the lift arithmetic correctly, and never touch the network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"

sys.path.insert(0, str(REPO_ROOT / "scripts"))

from eval_skill_lift import (  # noqa: E402
    EXIT_CONFIG,
    EXIT_OK,
    EXIT_THRESHOLD,
    KNOWN_ASSERTION_TYPES,
    Backend,
    EvalCase,
    HarnessError,
    ResponseCache,
    RoutingResult,
    TaskOutcome,
    build_backend,
    build_catalogue,
    build_routing_prompt,
    evaluate_thresholds,
    load_eval_cases,
    main,
    parse_routing_answer,
    read_frontmatter,
    score_routing,
    score_task,
    select_cases,
    select_installed,
)

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _write_skill(
    root: Path,
    name: str,
    description: str,
    cases: list[dict],
    write_evals: bool = True,
) -> Path:
    """Create a minimal skill package with an eval file."""
    skill_dir = root / name
    (skill_dir / "evals").mkdir(parents=True, exist_ok=True)
    frontmatter = (
        "---\n"
        "name: " + name + "\n"
        "description: " + json.dumps(description) + "\n"
        "license: MIT\n"
        "---\n\n"
        "# " + name + "\n\n## Overview\n\nA test skill.\n"
    )
    (skill_dir / "SKILL.md").write_text(frontmatter, encoding="utf-8")
    if write_evals:
        payload = {"skill_name": name, "evals": cases}
        (skill_dir / "evals" / "evals.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )
    return skill_dir


def _case(
    skill: str,
    case_id: int,
    assertions: list[dict],
    expected: str = "expected output text",
    preferred: list[str] = None,
) -> EvalCase:
    return EvalCase(
        skill_name=skill,
        raw_id=case_id,
        prompt="prompt for " + skill,
        expected_output=expected,
        assertions=assertions,
        preferred_targets=preferred or [],
    )


def _routing(
    case_id: str,
    skill: str,
    selected: str,
    extracted: bool = True,
) -> RoutingResult:
    return RoutingResult(
        case_id=case_id,
        skill_name=skill,
        selected=selected,
        extracted=extracted,
        note="",
        reason="",
        cached=False,
    )


def _outcome(
    case_id: str,
    skill: str,
    passed: bool,
    condition: str,
    gradeable: bool = True,
) -> TaskOutcome:
    return TaskOutcome(
        case_id=case_id,
        skill_name=skill,
        condition=condition,
        passed=passed,
        gradeable=gradeable,
        details=[],
        output="output",
        error=None,
    )


class _FakeBackend(Backend):
    """A backend that returns a fixed answer; used to test the CLI wiring."""

    name = "fake"

    def __init__(self, answer: str) -> None:
        super().__init__("fake-model")
        self.answer = answer

    def complete(self, prompt: str, system=None, max_tokens: int = 1024) -> str:
        return self.answer


# ---------------------------------------------------------------------------
# Eval files
# ---------------------------------------------------------------------------


class TestEvalFiles:
    """The real eval files must load and validate."""

    def test_real_eval_files_parse(self) -> None:
        catalogue = build_catalogue(SKILLS_DIR)
        result = load_eval_cases(SKILLS_DIR, catalogue)
        assert result.problems == []
        assert result.cases

    def test_real_cases_are_well_formed(self) -> None:
        catalogue = build_catalogue(SKILLS_DIR)
        result = load_eval_cases(SKILLS_DIR, catalogue)
        for case in result.cases:
            assert case.skill_name in catalogue
            assert case.prompt.strip()
            assert case.expected_output.strip()
            assert case.assertions
            for assertion in case.assertions:
                assert assertion.get("type") in KNOWN_ASSERTION_TYPES
            assert case.case_id == case.skill_name + "#" + str(case.raw_id)

    def test_real_cases_carry_routing_assertions(self) -> None:
        catalogue = build_catalogue(SKILLS_DIR)
        result = load_eval_cases(SKILLS_DIR, catalogue)
        gradeable = [case for case in result.cases if case.gradeable_for_routing]
        assert gradeable, "no case can be scored for routing"

    def test_malformed_eval_file_is_reported(self, tmp_path: Path) -> None:
        root = tmp_path / "skills"
        _write_skill(
            root,
            "demo",
            "demo skill",
            [
                {
                    "id": 1,
                    "prompt": "a prompt",
                    "expected_output": "an expected output",
                    "assertions": [{"type": "not_a_real_type", "value": True}],
                }
            ],
        )
        catalogue = build_catalogue(root)
        result = load_eval_cases(root, catalogue)
        assert result.problems
        assert any("unknown assertion type" in problem for problem in result.problems)

    def test_skill_name_mismatch_is_reported(self, tmp_path: Path) -> None:
        root = tmp_path / "skills"
        skill_dir = _write_skill(root, "demo", "demo skill", [])
        payload = {"skill_name": "other", "evals": []}
        (skill_dir / "evals" / "evals.json").write_text(json.dumps(payload), encoding="utf-8")
        catalogue = build_catalogue(root)
        result = load_eval_cases(root, catalogue)
        assert any("does not match" in problem for problem in result.problems)

    def test_skill_without_eval_file_is_listed(self, tmp_path: Path) -> None:
        root = tmp_path / "skills"
        _write_skill(root, "demo", "demo skill", [], write_evals=False)
        catalogue = build_catalogue(root)
        result = load_eval_cases(root, catalogue)
        assert result.skills_without_evals == ["demo"]
        assert result.problems == []


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------


class TestCatalogue:
    """The catalogue is what the model sees; it must match SKILL.md."""

    def test_catalogue_matches_frontmatter(self) -> None:
        catalogue = build_catalogue(SKILLS_DIR)
        for skill_dir in sorted(SKILLS_DIR.iterdir()):
            if not skill_dir.is_dir() or skill_dir.name.startswith((".", "_")):
                continue
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.is_file():
                continue
            frontmatter = read_frontmatter(skill_md)
            assert skill_dir.name in catalogue
            assert catalogue[skill_dir.name].name == frontmatter["name"]
            assert catalogue[skill_dir.name].description == frontmatter["description"]
            assert catalogue[skill_dir.name].description.strip()

    def test_catalogue_rejects_missing_directory(self, tmp_path: Path) -> None:
        with pytest.raises(HarnessError):
            build_catalogue(tmp_path / "does-not-exist")

    def test_installed_subset_restricts_the_catalogue(self) -> None:
        catalogue = build_catalogue(SKILLS_DIR)
        names = sorted(catalogue)[:2]
        subset = select_installed(catalogue, names)
        assert sorted(subset) == names

    def test_installed_subset_rejects_unknown_names(self) -> None:
        catalogue = build_catalogue(SKILLS_DIR)
        with pytest.raises(HarnessError):
            select_installed(catalogue, ["definitely-not-a-skill"])

    def test_installed_subset_is_visible_to_the_model(self, tmp_path: Path) -> None:
        root = tmp_path / "skills"
        _write_skill(
            root,
            "alpha",
            "handles alpha requests",
            [
                {
                    "id": 1,
                    "prompt": "alpha request",
                    "expected_output": "alpha output",
                    "assertions": [{"type": "should_trigger", "value": True}],
                }
            ],
        )
        _write_skill(
            root,
            "beta",
            "handles beta requests",
            [
                {
                    "id": 1,
                    "prompt": "beta request",
                    "expected_output": "beta output",
                    "assertions": [{"type": "should_trigger", "value": True}],
                }
            ],
        )
        catalogue = build_catalogue(root)
        installed = select_installed(catalogue, ["alpha"])
        prompt = build_routing_prompt(installed, "alpha request")
        assert "- alpha:" in prompt
        assert "- beta:" not in prompt


# ---------------------------------------------------------------------------
# Routing scoring
# ---------------------------------------------------------------------------


class TestRoutingScoring:
    """Routing decisions must be scored honestly, including the failures."""

    def _scenario(self) -> tuple[list[EvalCase], list[RoutingResult]]:
        cases = [
            _case("alpha", 1, [{"type": "should_trigger", "value": True}]),
            _case("alpha", 2, [{"type": "should_trigger", "value": True}]),
            _case(
                "alpha",
                3,
                [{"type": "should_not_trigger", "value": True}],
                preferred=["beta"],
            ),
            _case(
                "alpha",
                4,
                [{"type": "should_not_trigger", "value": True}],
                preferred=["beta"],
            ),
            _case("alpha", 5, [{"type": "should_trigger", "value": True}]),
        ]
        results = [
            _routing("alpha#1", "alpha", "alpha"),
            _routing("alpha#2", "alpha", "beta"),
            _routing("alpha#3", "alpha", "alpha"),
            _routing("alpha#4", "alpha", "beta"),
            _routing("alpha#5", "alpha", None),
        ]
        return cases, results

    def test_accuracy_counts_correct_decisions(self) -> None:
        cases, results = self._scenario()
        report = score_routing(cases, results)
        assert report["cases_scored"] == 5
        assert report["correct"] == 2
        assert report["accuracy"] == pytest.approx(0.4)
        assert report["strict_accuracy"] == pytest.approx(0.4)

    def test_abstention_is_counted_as_never_invoked(self) -> None:
        cases, results = self._scenario()
        report = score_routing(cases, results)
        assert report["abstentions"] == 1
        assert report["abstention_rate"] == pytest.approx(0.2)
        assert report["never_invoked_positive_cases"] == 1

    def test_precision_and_recall_per_skill(self) -> None:
        cases, results = self._scenario()
        report = score_routing(cases, results)
        per_skill = {row["skill"]: row for row in report["per_skill"]}
        alpha = per_skill["alpha"]
        assert alpha["positives"] == 3
        assert alpha["negatives"] == 2
        assert alpha["true_positives"] == 1
        assert alpha["false_positives"] == 1
        assert alpha["false_negatives"] == 2
        assert alpha["false_triggers"] == 1
        assert alpha["precision"] == pytest.approx(0.5)
        assert alpha["recall"] == pytest.approx(1 / 3)
        beta = per_skill["beta"]
        assert beta["true_positives"] == 1
        assert beta["false_positives"] == 1
        assert beta["false_negatives"] == 1
        assert beta["precision"] == pytest.approx(0.5)
        assert beta["recall"] == pytest.approx(0.5)

    def test_confusion_matrix_records_the_stolen_case(self) -> None:
        cases, results = self._scenario()
        report = score_routing(cases, results)
        pairs = {(row["from"], row["to"]): row["count"] for row in report["confusion"]}
        assert pairs[("alpha", "beta")] == 1
        assert pairs[("beta", "alpha")] == 1
        assert pairs[("alpha", "(none)")] == 1
        stolen = [row for row in report["confusion"] if row["from"] == "alpha" and row["to"] == "beta"]
        assert stolen and stolen[0]["definite"] is True

    def test_unparsable_reply_counts_as_abstention(self) -> None:
        cases = [_case("alpha", 1, [{"type": "should_trigger", "value": True}])]
        results = [_routing("alpha#1", "alpha", None, extracted=False)]
        report = score_routing(cases, results)
        assert report["parse_failures"] == 1
        assert report["accuracy"] == pytest.approx(0.0)

    def test_routing_answer_parsing(self) -> None:
        valid = {"alpha", "beta"}
        selected, extracted, _ = parse_routing_answer(
            '{"skill": "alpha", "reason": "fits"}', valid
        )
        assert selected == "alpha" and extracted
        selected, extracted, _ = parse_routing_answer('{"skill": null}', valid)
        assert selected is None and extracted
        selected, extracted, note = parse_routing_answer(
            '{"skill": "gamma", "reason": "x"}', valid
        )
        assert selected == "gamma" and extracted
        assert "not installed" in note
        selected, extracted, _ = parse_routing_answer("no idea", valid)
        assert selected is None and not extracted


# ---------------------------------------------------------------------------
# Task mode / lift
# ---------------------------------------------------------------------------


class TestTaskScoring:
    """Paired scoring and the lift arithmetic."""

    def _cases(self) -> list[EvalCase]:
        return [
            _case("alpha", 1, [{"type": "behavior", "value": "does the thing"}]),
            _case("alpha", 2, [{"type": "behavior", "value": "does the other thing"}]),
            _case("alpha", 3, [{"type": "behavior", "value": "does the third thing"}]),
        ]

    def test_lift_is_with_minus_without(self) -> None:
        cases = self._cases()
        with_outcomes = [
            _outcome("alpha#1", "alpha", True, "with-skill"),
            _outcome("alpha#2", "alpha", True, "with-skill"),
            _outcome("alpha#3", "alpha", False, "with-skill"),
        ]
        without_outcomes = [
            _outcome("alpha#1", "alpha", True, "without-skill"),
            _outcome("alpha#2", "alpha", False, "without-skill"),
            _outcome("alpha#3", "alpha", False, "without-skill"),
        ]
        report = score_task(cases, with_outcomes, without_outcomes)
        assert report["gradeable_cases"] == 3
        assert report["with_pass"] == 2
        assert report["without_pass"] == 1
        assert report["with_pass_rate"] == pytest.approx(2 / 3)
        assert report["without_pass_rate"] == pytest.approx(1 / 3)
        assert report["lift"] == pytest.approx(1 / 3)
        assert report["improved"] == 1
        assert report["regressed"] == 0
        assert report["unchanged"] == 2

    def test_lift_can_be_negative_when_a_skill_hurts(self) -> None:
        cases = self._cases()
        with_outcomes = [
            _outcome("alpha#1", "alpha", False, "with-skill"),
            _outcome("alpha#2", "alpha", False, "with-skill"),
            _outcome("alpha#3", "alpha", False, "with-skill"),
        ]
        without_outcomes = [
            _outcome("alpha#1", "alpha", True, "without-skill"),
            _outcome("alpha#2", "alpha", True, "without-skill"),
            _outcome("alpha#3", "alpha", True, "without-skill"),
        ]
        report = score_task(cases, with_outcomes, without_outcomes)
        assert report["lift"] == pytest.approx(-1.0)
        assert report["regressed"] == 3
        assert report["improved"] == 0

    def test_ungradeable_cases_are_skipped_not_counted(self) -> None:
        cases = [_case("alpha", 1, [{"type": "should_trigger", "value": True}])]
        with_outcomes = [_outcome("alpha#1", "alpha", False, "with-skill", gradeable=False)]
        without_outcomes = [
            _outcome("alpha#1", "alpha", False, "without-skill", gradeable=False)
        ]
        report = score_task(cases, with_outcomes, without_outcomes)
        assert report["gradeable_cases"] == 0
        assert report["lift"] is None
        assert report["skipped_cases"] == 1


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------


class TestThresholds:
    """Thresholds must produce a non-zero exit code when they are not met."""

    def test_threshold_violation_is_reported(self) -> None:
        report = {"routing": {"accuracy": 0.4}, "task": {"lift": -0.1}}
        violations = evaluate_thresholds(report, 0.8, 0.0)
        assert len(violations) == 2
        assert any("routing accuracy" in violation for violation in violations)
        assert any("skill lift" in violation for violation in violations)

    def test_threshold_pass_has_no_violation(self) -> None:
        report = {"routing": {"accuracy": 0.9}, "task": {"lift": 0.2}}
        assert evaluate_thresholds(report, 0.8, 0.0) == []

    def test_missing_measurement_is_a_violation(self) -> None:
        report = {"routing": {}, "task": {}}
        violations = evaluate_thresholds(report, 0.8, 0.1)
        assert len(violations) == 2

    def _single_skill_repo(self, tmp_path: Path) -> Path:
        root = tmp_path / "skills"
        _write_skill(
            root,
            "demo",
            "handles demo requests",
            [
                {
                    "id": 1,
                    "prompt": "a demo request",
                    "expected_output": "a demo expected output",
                    "assertions": [{"type": "should_trigger", "value": True}],
                }
            ],
        )
        return root

    def test_cli_exits_non_zero_when_accuracy_is_below_threshold(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = self._single_skill_repo(tmp_path)
        monkeypatch.setattr(
            "eval_skill_lift.build_backend",
            lambda *args, **kwargs: _FakeBackend('{"skill": "somewhere-else"}'),
        )
        code = main(
            [
                "--skills-dir",
                str(root),
                "--skills",
                "demo",
                "--no-cache",
                "--min-routing-accuracy",
                "0.5",
            ]
        )
        assert code == EXIT_THRESHOLD

    def test_cli_exits_zero_when_accuracy_meets_threshold(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = self._single_skill_repo(tmp_path)
        monkeypatch.setattr(
            "eval_skill_lift.build_backend",
            lambda *args, **kwargs: _FakeBackend('{"skill": "demo"}'),
        )
        code = main(
            [
                "--skills-dir",
                str(root),
                "--skills",
                "demo",
                "--no-cache",
                "--min-routing-accuracy",
                "0.5",
            ]
        )
        assert code == EXIT_OK

    def test_stub_backend_does_not_enforce_thresholds(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        root = self._single_skill_repo(tmp_path)
        code = main(
            [
                "--skills-dir",
                str(root),
                "--skills",
                "demo",
                "--backend",
                "stub",
                "--no-cache",
                "--min-routing-accuracy",
                "0.99",
            ]
        )
        captured = capsys.readouterr()
        assert code == EXIT_OK
        assert "not** enforced" in captured.out


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


class TestCache:
    """The cache makes re-runs free and the results auditable."""

    def test_cache_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "cache.jsonl"
        cache = ResponseCache(path)
        key = ResponseCache.make_key("stub", "model", "routing", "request")
        cache.put(
            key,
            {
                "key": key,
                "backend": "stub",
                "model": "model",
                "kind": "routing",
                "case_id": "alpha#1",
                "request_sha256": "abc",
                "response": '{"skill": "alpha"}',
                "timestamp": "2026-01-01T00:00:00Z",
            },
        )
        assert path.is_file()
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(lines) == 1
        assert json.loads(lines[0])["response"] == '{"skill": "alpha"}'

        reloaded = ResponseCache(path)
        assert reloaded.get(key) == '{"skill": "alpha"}'
        assert reloaded.hits == 1
        assert reloaded.misses == 0

    def test_cache_miss_is_counted(self, tmp_path: Path) -> None:
        cache = ResponseCache(tmp_path / "cache.jsonl")
        assert cache.get("nothing") is None
        assert cache.misses == 1
        assert cache.hits == 0

    def test_cache_keys_are_stable_and_distinct(self) -> None:
        first = ResponseCache.make_key("stub", "model", "routing", "request")
        second = ResponseCache.make_key("stub", "model", "routing", "request")
        third = ResponseCache.make_key("stub", "model", "task", "request")
        assert first == second
        assert first != third

    def test_no_cache_leaves_the_filesystem_alone(self, tmp_path: Path) -> None:
        path = tmp_path / "cache.jsonl"
        cache = ResponseCache(None)
        key = ResponseCache.make_key("stub", "model", "routing", "request")
        cache.put(key, {"key": key, "response": "x"})
        assert not path.exists()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class TestCli:
    """The command line must be safe, deterministic and offline by default."""

    def test_dry_run_calls_no_model(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        def explode(*args, **kwargs):
            raise AssertionError("the dry run must not build a backend")

        monkeypatch.setattr("eval_skill_lift.build_backend", explode)
        code = main(["--dry-run", "--no-cache"])
        captured = capsys.readouterr()
        assert code == EXIT_OK
        assert "no model was called" in captured.out
        assert "Model calls planned" in captured.out
        assert "Network access" in captured.out

    def test_dry_run_reports_the_case_count(
        self, capsys: pytest.CaptureFixture
    ) -> None:
        code = main(["--dry-run", "--no-cache"])
        captured = capsys.readouterr()
        assert code == EXIT_OK
        assert "Cases selected" in captured.out
        assert "Cost driver" in captured.out

    def test_stub_run_is_labelled_as_a_smoke_run(self, capsys: pytest.CaptureFixture) -> None:
        code = main(["--mode", "routing", "--backend", "stub", "--no-cache", "--max-cases", "3"])
        captured = capsys.readouterr()
        assert code == EXIT_OK
        assert "STUB SMOKE RUN" in captured.out
        assert "synthetic" in captured.out
        assert "a measurement" in captured.out

    def test_installed_subset_is_applied_by_the_cli(
        self, tmp_path: Path, capsys: pytest.CaptureFixture
    ) -> None:
        root = tmp_path / "skills"
        for name in ("alpha", "beta"):
            _write_skill(
                root,
                name,
                "handles " + name + " requests",
                [
                    {
                        "id": 1,
                        "prompt": name + " request",
                        "expected_output": "a " + name + " expected output",
                        "assertions": [{"type": "should_trigger", "value": True}],
                    }
                ],
            )
        report_path = tmp_path / "report.json"
        code = main(
            [
                "--skills-dir",
                str(root),
                "--installed",
                "alpha",
                "--backend",
                "stub",
                "--no-cache",
                "--output",
                str(report_path),
                "--json",
            ]
        )
        assert code == EXIT_OK
        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["installed_skills"] == ["alpha"]
        assert report["installed_count"] == 1
        assert report["catalogue_size"] == 2
        for row in report["routing"]["cases"]:
            assert row["selected"] in (None, "alpha")

    def test_report_mode_regenerates_markdown(self, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
        report_path = tmp_path / "report.json"
        code = main(
            [
                "--mode",
                "routing",
                "--backend",
                "stub",
                "--no-cache",
                "--max-cases",
                "2",
                "--output",
                str(report_path),
            ]
        )
        assert code == EXIT_OK
        capsys.readouterr()
        code = main(["--report", str(report_path)])
        captured = capsys.readouterr()
        assert code == EXIT_OK
        assert "# Skill Lift report - routing" in captured.out
        assert "Routing accuracy" in captured.out

    def test_report_mode_reports_a_missing_file(self, tmp_path: Path) -> None:
        assert main(["--report", str(tmp_path / "nope.json")]) == EXIT_CONFIG

    def test_selection_is_deterministic(self) -> None:
        catalogue = build_catalogue(SKILLS_DIR)
        result = load_eval_cases(SKILLS_DIR, catalogue)
        first = select_cases(result.cases, None, 7)
        second = select_cases(result.cases, None, 7)
        assert [case.case_id for case in first] == [case.case_id for case in second]
        assert len(first) == 7

    def test_api_keys_are_never_persisted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sentinel-key-value")
        backend = build_backend("anthropic")
        described = json.dumps(backend.describe())
        assert "sentinel-key-value" not in described
        cache = ResponseCache(tmp_path / "cache.jsonl")
        key = ResponseCache.make_key("anthropic", backend.model, "routing", "req")
        cache.put(key, {"key": key, "response": "ok", "backend": "anthropic"})
        assert "sentinel-key-value" not in cache.path.read_text(encoding="utf-8")
