import pytest

from backend.web_objectives import autonomous_plan
from backend.web_state import feature_coverage
from tests.travel_site import TravelSite


def test_exploration_does_not_submit_or_mutate_forms():
    site = TravelSite().start()
    try:
        data = autonomous_plan(site.url, exploration_budget=2)["model"]
        assert len(data["exploration"]) <= 2
        assert data["visited"] and data["states"]
        for state in data["states"].values():
            for frame in state["frames"]:
                for edge in frame["edges"]:
                    if edge["relation"] == "belongs_to":
                        assert frame["components"][edge["from"]]["probe"] is None
        assert all(f["status"] in {"Requirements needed", "Not tested", "Blocked", "Inconclusive"}
                   for f in data["features"].values())
    finally:
        site.stop()


@pytest.mark.parametrize("checks", [0, 1])
def test_interaction_never_proves_property(checks):
    row = dict(contract_id="probe", observed_features={"menu": "Not tested"},
               checks=checks, outcome="passed", contract_evidence=[])
    assert feature_coverage([row]) == {"menu": "Not tested", "Property probe": "Inconclusive"}


def test_contract_only_does_not_imply_unreachable_page():
    from backend.agents.reporter import decide_verdict
    verdict, reasons, _ = decide_verdict(dict(contract_only=True, test_cases=[dict(manifest_digest="m")]))
    assert verdict == "Insufficient Evidence"
    assert "not assessed" in reasons[0]
