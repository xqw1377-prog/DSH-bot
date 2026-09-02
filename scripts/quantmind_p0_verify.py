#!/usr/bin/env python3
"""运行 QuantMind P0 隔离复验并写出证据报告。"""

from pathlib import Path

from dsh_research_verify.report import write_report


def main() -> None:
    path = write_report()
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
