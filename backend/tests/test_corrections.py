import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from analyst import AnalystAgent, FakeLLMProvider, MAIProvider
from api.main import app, get_pipeline
from model_checker import VerificationResult, VerificationStatus, generate_tla, TLCConfig
from orchestration import CasePipeline


TEXT = "Заявка. Cancel отменяет заявку, не меняя approved. Запретить исполнение после отмены."


@pytest.fixture
def session():
    checker = Mock(return_value=VerificationResult(status=VerificationStatus.PROPERTY_VIOLATED))
    pipeline = CasePipeline(AnalystAgent(FakeLLMProvider(), checker))
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        with TestClient(app) as client:
            saved = pipeline.analyze(TEXT)
            yield client, pipeline, f"/api/v2/cases/{saved.case_id}", saved
    finally:
        app.dependency_overrides.pop(get_pipeline, None)


def test_preview_does_not_change_or_verify_original(session):
    client, pipeline, url, saved = session
    before = pipeline.cases[saved.case_id].analysis.model_dump()
    response = client.post(url + "/suggest")
    assert response.status_code == 200
    change = response.json()
    assert change["before"] == "не меняя approved"
    assert pipeline.cases[saved.case_id].analysis.model_dump() == before
    assert pipeline.agent.checker.call_count == 1
    assert client.post(url + "/generate").status_code == 409
    pipeline.agent.checker.return_value = VerificationResult(status=VerificationStatus.PROPERTY_HOLDS)
    new_text = TEXT.replace(change["before"], change["after"])
    new = client.post("/api/v2/cases", json={"requirements": new_text}).json()
    assert new["case_id"] != saved.case_id and not new["accepted"]
    assert new["model_fingerprint"] != saved.model_fingerprint
    assert pipeline.agent.checker.call_count == 2
    assert client.post("/api/v2/cases/" + new["case_id"] + "/suggest").status_code == 409


def test_specification_matches_checker(session):
    client, pipeline, url, saved = session
    model = saved.analysis.behavioral_model
    expected = generate_tla(model, max_states=TLCConfig.from_env().max_states)
    assert client.get(url + "/specifications").json() == [
        {"property": model.properties[0].name, "tla": expected.tla, "cfg": expected.cfg},
    ]
    assert pipeline.agent.checker.call_count == 1
    client.delete(url)
    assert client.get(url + "/specifications").status_code == 404
    assert client.post(url + "/suggest").status_code == 404


def test_recorded_never_calls_mai(session):
    client, pipeline, url, _ = session
    pipeline.source_mode = "recorded"
    pipeline.agent.provider = Mock(spec=MAIProvider)
    assert client.post(url + "/suggest").status_code == 409
    pipeline.agent.provider.complete.assert_not_called()


@pytest.mark.parametrize(("before", "after", "status"), [
    ("не меняя approved", "сбрасывая approved=false", 200),
    ("чужая цитата", "новое значение", 422),
    ("а", "б", 422),
    ("Cancel", "  ", 422),
    ("Cancel", "Cancel", 422),
    ("", "новый текст", 502),
])
def test_mai_quote_validation(session, before, after, status):
    client, pipeline, url, _ = session
    provider = Mock(spec=MAIProvider)
    pipeline.agent.provider = provider
    provider.complete.return_value = json.dumps({"before": before, "after": after, "reason": "Гипотеза"})
    response = client.post(url + "/suggest")
    assert response.status_code == status
    context = json.loads(provider.complete.call_args.args[0][1]["content"])
    assert context["requirements"] == TEXT
    assert "stdout" not in context["verification"]
    assert "stderr" not in context["verification"]
    assert pipeline.agent.checker.call_count == 1
