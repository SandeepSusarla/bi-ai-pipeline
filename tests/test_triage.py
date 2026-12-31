"""The triage agent: what it sends to Claude, what it posts, and that it always alerts."""

import json
from types import SimpleNamespace

import pytest
import requests

from agents.triage import triage as agent
from agents.triage.redact import redact
from agents.triage.triage import Triage

REPORT = {
    "dag_id": "daily_pipeline",
    "task_id": "dbt.dim_sellers.test",
    "shop_day": "2018-01-19",
    "attempt": 3,
    "error_type": "AirflowException",
    "error": "dbt command failed, password=hunter22",
    "log_tail": [
        "Failure in test accepted_values_dim_sellers",
        "Got 22 results",
        "key sk-ant-abc123",
    ],
    "dbt_run_results": {
        "results": [
            {
                "unique_id": "test.bi_ai_pipeline.accepted_values_dim_sellers",
                "status": "fail",
                "failures": 22,
                "message": "Got 22 results, configured to fail if != 0",
            },
            {"unique_id": "test.ok", "status": "pass", "failures": 0, "message": None},
        ]
    },
}
ANSWER = Triage(
    summary="A test on dim_sellers failed.",
    root_cause="22 rows have a state that the test does not accept.",
    evidence="Got 22 results",
    suggested_fix=["Look at the 22 rows.", "Correct the list or the data. <!channel>"],
    confidence="high",
)


class FakeClient:
    def __init__(self, answer=ANSWER, stop_reason="end_turn"):
        self.requests = []
        self.messages = self
        self.reply = SimpleNamespace(
            parsed_output=answer,
            stop_reason=stop_reason,
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
        )

    def parse(self, **request):
        self.requests.append(request)
        return self.reply


def test_claude_gets_the_failed_test_but_no_secret():
    client = FakeClient()
    triage, cost = agent.explain(REPORT, client)
    prompt = client.requests[0]["messages"][0]["content"]
    assert "accepted_values_dim_sellers" in prompt and '"failing_rows": 22' in prompt
    assert "test.ok" not in prompt
    assert "hunter22" not in prompt and "sk-ant-abc123" not in prompt
    assert "tools" not in client.requests[0]  # it can only write text
    assert triage is ANSWER and cost == pytest.approx(0.0002)


def test_the_alert_has_cause_evidence_and_fix():
    text = agent.slack_text(REPORT, ANSWER)
    assert "*daily_pipeline / dbt.dim_sellers.test failed*, shop day 2018-01-19" in text
    assert "high confidence" in text and "`Got 22 results`" in text
    assert "1. Look at the 22 rows." in text
    assert "nothing was changed" in text
    assert "<!channel>" not in text  # text from outside can't ping everyone


def test_an_alert_goes_out_even_without_claude(tmp_path, monkeypatch):
    posted = []
    monkeypatch.setattr(agent, "post_to_slack", posted.append)
    monkeypatch.setattr(agent.anthropic, "Anthropic", lambda **_: FakeClient(None, "refusal"))
    path = tmp_path / "report.json"
    path.write_text(json.dumps(REPORT))
    assert agent.main([str(path)]) == 0
    assert "dbt.dim_sellers.test failed" in posted[0]
    assert "No explanation" in posted[0] and "hunter22" not in posted[0]


def test_the_webhook_url_never_shows_in_an_error(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T0/B0/verysecret")

    def fail(url, **_):
        raise requests.ConnectionError(f"can't connect to {url}")

    monkeypatch.setattr(agent.requests, "post", fail)
    with pytest.raises(RuntimeError) as error:
        agent.post_to_slack("x")
    assert "verysecret" not in str(error.value)


@pytest.mark.parametrize(
    "secret",
    [
        "sk-ant-api03-AbC_123-xyz",
        "AKIA" + "IOSFODNN7EXAMPLE",
        "https://hooks.slack.com/services/T000/B000/XXXX",
        "postgresql://olist:s3cretpw@localhost:5432/olist",
        "PARTNER_HASH_SALT=0f1e2d3c4b5a",
        '"password": "s3cretpw"',
        "myorg-myacct.snowflakecomputing.com",
        "jane.doe@example.com",
        "861eff4711a542e4b93843c6dd7febb0",
        "-----BEGIN PRIVATE KEY-----\nMIIabc\nxyz",
    ],
)
def test_secrets_are_found_by_their_shape(secret):
    core = {"postgresql": "s3cretpw", "PARTNER": "0f1e2d3c4b5a", '"password"': "s3cretpw"}
    needle = next((v for k, v in core.items() if secret.startswith(k)), secret.split("\n")[-1])
    assert needle not in redact(f"before {secret} after")


def test_normal_log_lines_survive():
    line = "12:01:02  Failure in test not_null_fct_orders_order_id (models/marts/_marts.yml)"
    assert redact(line) == line
    line = "Database Error in model fct_orders: 001003 (42000)"
    assert redact(line) == line
