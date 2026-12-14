"""Отказ судьи, возврат кода, конечный бюджет и изоляция попыток."""

import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

import httpx
import pytest

from analyst import JavaGenerator, MAIProvider
from api import main
from java_runner import JavaCheckStatus
from orchestration import CasePipeline
from test_orchestration import Generator, Reviewer, make_pipeline, passed_runner, failed_runner
from test_pipeline_lifecycle import accepted


class Revising(Generator):
    def __init__(self):
        self.repairs = []

    def revise(self, requirements, model, model_fingerprint, previous, feedback):
        self.repairs.append((previous, feedback))
        artifact = previous.model_copy(deep=True)
        artifact.files[0].content += f" // версия {len(self.repairs) + 1}"
        return artifact


class Judge(Reviewer):
    def __init__(self, rejections):
        self.rejections = rejections
        self.calls = 0

    def review(self, *args):
        self.calls += 1
        self.approved = self.calls > self.rejections
        return super().review(*args)


def setup_loop(rejections=1, limit=3, runner=passed_runner):
    return CasePipeline(make_pipeline().agent, generator=Revising(), reviewer=Judge(rejections),
                        runner=runner, max_attempts=limit)


def test_return_to_developer_and_export_history():
    p = setup_loop()
    key = accepted(p).case_id
    report = p.generate(key)
    assert report.status == "READY" and report.max_attempts == 3
    assert [a.status for a in report.attempts] == ["REVIEW_REJECTED", "READY"]
    assert report.attempts[0].artifact_fingerprint != report.artifact_fingerprint
    assert report.attempts[1].artifact_fingerprint == report.artifact_fingerprint
    assert "guard не проверен" in p.generator.repairs[0][1]
    assert p.generator.repairs[0][0].files[0].content == "class Machine {}"
    assert p.reviewer.calls == 2
    with ZipFile(io.BytesIO(p.download(key))) as archive:
        assert json.loads(archive.read("report.json"))["attempts"] == report.model_dump(mode="json")["attempts"]
        assert archive.read("sources/Machine.java").decode().endswith("версия 2")
    assert len(p.generate(key).attempts) == 1


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_exhausted_budget_never_calls_runner(limit):
    p = setup_loop(8, limit, runner=lambda *_: pytest.fail("Запуск до одобрения"))
    report = p.generate(accepted(p).case_id)
    assert report.status == "REVIEW_REJECTED"
    assert len(report.attempts) == p.reviewer.calls == limit
    assert len(p.generator.repairs) == limit - 1
    assert report.compile_and_check is None


@pytest.mark.parametrize("status", [JavaCheckStatus.COMPILE_ERROR, JavaCheckStatus.BEHAVIOR_VIOLATED])
def test_java_failure_requires_new_judgment(status):
    def runner(artifact, model):
        if p.generator.repairs:
            return passed_runner(artifact, model)
        check = failed_runner(artifact, model)
        check.status = status
        check.stderr = "Machine.java:11: syntax"
        return check
    p = setup_loop(0, runner=runner)
    report = p.generate(accepted(p).case_id)
    assert report.status == "READY"
    assert p.reviewer.calls == 2
    assert status.value in p.generator.repairs[0][1]
    assert report.attempts[0].status == "JAVA_CHECK_FAILED"


def test_environment_failure_is_not_a_code_defect():
    def unavailable(*args):
        return failed_runner(*args).model_copy(update={"status": JavaCheckStatus.ENVIRONMENT_UNAVAILABLE})
    p = setup_loop(0, runner=unavailable)
    report = p.generate(accepted(p).case_id)
    assert report.status == "JAVA_CHECK_FAILED" and len(report.attempts) == 1
    assert not p.generator.repairs


def test_repair_failure_preserves_history_without_stale_source():
    p = setup_loop()
    def fail(*args):
        raise RuntimeError("SECRET")
    p.generator.revise = fail
    report = p.generate(accepted(p).case_id)
    assert [a.status for a in report.attempts] == ["REVIEW_REJECTED", "PIPELINE_ERROR"]
    assert report.artifact is report.review is report.compile_and_check is None
    assert "SECRET" not in report.model_dump_json()


def test_delete_while_fixing_stops_before_second_judgment():
    p = setup_loop()
    key = accepted(p).case_id
    def revoke(*args):
        p.delete(key)
        return args[-2]
    p.generator.revise = revoke
    report = p.generate(key)
    assert report.status == "PIPELINE_ERROR" and not report.attempts
    assert p.reviewer.calls == 1


def test_real_request_carries_previous_code_and_feedback():
    p = setup_loop()
    key = accepted(p).case_id
    previous = p.generator.generate("", None, p.cases[key].model_fingerprint)
    previous.instruction = "FIRE"
    def handler(request):
        payload = json.loads(request.content)
        data = json.loads(payload["messages"][1]["content"])
        assert data["revision"]["feedback"] == "Исправить Execute"
        assert data["revision"]["previous"]["files"][0]["content"] == previous.files[0].content
        assert data["model_fingerprint"] == previous.model_fingerprint
        return httpx.Response(200, json={"model": "developer", "choices": [
            {"message": {"content": previous.model_dump_json()}, "finish_reason": "stop"}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        generator = JavaGenerator(MAIProvider("offline", "developer", client=client))
        result = generator.revise("Текст", p.cases[key].model, previous.model_fingerprint, previous, "Исправить Execute")
        assert result.generator_model == "developer"


def test_first_parallel_requests_share_one_case_store(monkeypatch):
    agent = make_pipeline().agent
    monkeypatch.setattr(main, "get_agent", lambda: (time.sleep(0.03), agent)[1])
    monkeypatch.setattr(main, "get_setting", lambda name, default=None: default)
    main._shared_pipeline.cache_clear()
    try:
        with ThreadPoolExecutor(4) as pool:
            instances = list(pool.map(lambda _: main.get_pipeline(), range(4)))
        assert all(p is instances[0] for p in instances)
    finally:
        main._shared_pipeline.cache_clear()


@pytest.mark.parametrize("bad", [0, 4, True])
def test_reject_invalid_budget(bad):
    with pytest.raises(ValueError):
        setup_loop(limit=bad)
