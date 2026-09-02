from enum import StrEnum


class Market(StrEnum):
    A_SHARE = "A_SHARE"
    CRYPTO = "CRYPTO"


class OrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(StrEnum):
    """订单状态机，见 PRD 附录 A.1。"""

    INTENT_CREATED = "INTENT_CREATED"
    RISK_PASSED = "RISK_PASSED"
    APPROVAL_PENDING = "APPROVAL_PENDING"
    APPROVED = "APPROVED"
    SUBMITTED = "SUBMITTED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"
    RECONCILING = "RECONCILING"
    FAILED = "FAILED"


class StrategyStage(StrEnum):
    """策略进化状态机，见 PRD 10.4。"""

    DRAFT = "DRAFT"
    BACKTESTED = "BACKTESTED"
    VALIDATED = "VALIDATED"
    PAPER = "PAPER"
    SHADOW = "SHADOW"
    APPROVED = "APPROVED"
    CANARY = "CANARY"
    PRODUCTION = "PRODUCTION"
    RETIRED = "RETIRED"
    ROLLED_BACK = "ROLLED_BACK"


class ApprovalStatus(StrEnum):
    """审批状态机。

    REQUESTED -> APPROVED -> CONSUMING -> CONSUMED
    REQUESTED -> REJECTED / EXPIRED
    一个审批只能被消费一次（一次性订单凭据）。
    """

    REQUESTED = "REQUESTED"
    APPROVED = "APPROVED"
    CONSUMING = "CONSUMING"
    CONSUMED = "CONSUMED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class IncidentStatus(StrEnum):
    """事故状态机，见 PRD 附录 A.2。"""

    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    MITIGATING = "MITIGATING"
    MITIGATED = "MITIGATED"
    RECOVERING = "RECOVERING"
    RESOLVED = "RESOLVED"
    REVIEWED = "REVIEWED"


class IntelGrade(StrEnum):
    """情报分级。第一时间执行不等于看到推文就下单。"""

    OFFICIAL_PREAUTH = "OFFICIAL_PREAUTH"
    OFFICIAL_UNCLEAR = "OFFICIAL_UNCLEAR"
    SECONDARY_CONSENSUS = "SECONDARY_CONSENSUS"
    OBSERVE = "OBSERVE"
    RISK_REDUCE = "RISK_REDUCE"
    RISK_INCREASE = "RISK_INCREASE"


class ExecutionLane(StrEnum):
    """决策可进入的执行车道。Live 必须另开门禁。"""

    OBSERVE = "OBSERVE"
    SHADOW = "SHADOW"
    ADVICE = "ADVICE"
    PROTECT = "PROTECT"
    PAPER = "PAPER"
    LIVE_BLOCKED = "LIVE_BLOCKED"


class TaskStatus(StrEnum):
    """Bot 任务状态机，见 PRD 附录 A.3。"""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_FOR_TOOL = "WAITING_FOR_TOOL"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ResearchKind(StrEnum):
    """QuantMind P0 研究候选类型。与交易 OptimizationCandidate 分开。"""

    FACTOR = "FACTOR"
    MODEL = "MODEL"
    STRATEGY = "STRATEGY"


class ResearchStage(StrEnum):
    """研究候选区状态。P0 最高只到 SHADOW_QUEUED，不能晋级或下单。"""

    RECEIVED = "RECEIVED"
    DSH_VERIFIED = "DSH_VERIFIED"
    SHADOW_QUEUED = "SHADOW_QUEUED"
    REJECTED = "REJECTED"
    QUANTMIND_UNAVAILABLE = "QUANTMIND_UNAVAILABLE"
