from pathlib import Path


def test_source_tree_has_no_quantmind_or_trading_imports():
    root = Path(__file__).resolve().parents[1] / "src" / "dsh_research_verify"
    forbidden = (
        "quant_gateway",
        "strategy_evolution",
        "dsh_runtime",
        "approval_store",
    )
    for path in root.glob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                for token in forbidden:
                    assert token not in stripped, f"{path.name} imports {token}"
