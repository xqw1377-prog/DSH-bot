"""研究候选区。不写 Gateway / Evolution，不能晋级或下单。"""

from __future__ import annotations

from dsh_contracts import ResearchCandidate, ResearchStage


class CandidateZone:
    def __init__(self) -> None:
        self._items: dict[str, ResearchCandidate] = {}

    def put(self, candidate: ResearchCandidate) -> ResearchCandidate:
        if candidate.can_apply or candidate.can_promote or candidate.can_submit_order:
            raise PermissionError("candidate zone rejects trading flags")
        self._items[candidate.candidate_id] = candidate
        return candidate

    def get(self, candidate_id: str) -> ResearchCandidate | None:
        return self._items.get(candidate_id)

    def list(self) -> list[ResearchCandidate]:
        return list(self._items.values())

    def promote(self, *_args, **_kwargs) -> None:
        raise PermissionError("P0 candidate zone cannot promote strategies")

    def submit_order(self, *_args, **_kwargs) -> None:
        raise PermissionError("P0 candidate zone cannot submit orders")

    def approve(self, *_args, **_kwargs) -> None:
        raise PermissionError("P0 candidate zone cannot approve")


def mark_shadow_queued(candidate: ResearchCandidate) -> ResearchCandidate:
    """验证成功只进入 Shadow 候选，不激活策略。"""
    return candidate.model_copy(
        update={
            "stage": ResearchStage.SHADOW_QUEUED,
            "can_apply": False,
            "can_promote": False,
            "can_submit_order": False,
        }
    )
