from dsh_research_verify.report import STATUS_FREEZE, render
from dsh_research_verify.pipeline import run_p0


def test_report_does_not_claim_real_quantmind_verify():
    text = render(run_p0())
    assert "P0-A PASS" in text
    assert "P0-B NO-EVIDENCE" in text
    assert "P1 HOLD" in text
    assert "NOT-DONE" in text
    assert "NO-GO" in text
    assert "DENIED" in text
    assert "不是“QuantMind真实能力复验”" in text
    assert STATUS_FREEZE["enter_p1"] == "NO-GO"
    assert STATUS_FREEZE["trading_permission"] == "DENIED"
