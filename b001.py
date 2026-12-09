from typing import Literal
import re
import unicodedata
from enum import Enum
from datetime import date

class FieldState(Enum):
    MISSING = "missing" # 字段缺失
    UNREADABLE = "unreadable" # 字段存在，但无法读取


# 包装最长边达到对应版本的阈值时，标签必须印在或贴在外包装上。
SMALL_PACKAGE_THRESHOLD_MM = {
    "3.0": 100,
    "3.1": 80,
}


def has_label_number_conflict(package_labels: list[dict]) -> bool:
    """检查是否有多个未作废的标签编号"""
    numbers = set()

    for label in package_labels:
        if label["is_void"]:
            continue

        material_number = label["material_number"]
        if isinstance(material_number, str):
            # 用编号比较规则统一格式，再统计不同的已读编号。
            numbers.add(normalize_material_number(material_number))

    return len(numbers) >= 2


def has_certificate_period_conflict(certificates: list[dict]) -> bool:
    """判断是否两份未作废证明的编号相同，但有效起始日或截止日不同"""
    periods_by_number: dict[str, tuple[date, date]] = {}

    for certificate in certificates:
        if certificate["is_void"]:
            continue

        number = certificate["material_number"]
        start = certificate["start"]
        end = certificate["end"]

        # 本步骤只比较能完整读出并解析的有效期。
        if not all(isinstance(value, str) for value in (number, start, end)):
            continue

        try:
            period = (parse_rule_date(start), parse_rule_date(end))
        except ValueError:
            continue

        number = normalize_material_number(number)
        previous_period = periods_by_number.get(number)

        if previous_period is not None and previous_period != period:
            return True

        periods_by_number[number] = period

    return False




def audit_b001(task: dict, facts: dict) -> dict:

    """B001 规则的完整审核入口"""

    # task：商品审核任务，包含商家申报信息、规则版本、审核日期等。
    # facts：从商品材料中提取出来的事实。


    metadata = task["metadata"]

    # 根据商家申报的商品信息，判断该商品是否适用 B001 规则，并记录缺失的字段。
    applicability, missing_fields = check_b001_applicability(metadata)

    if applicability == "not_applicable":
        return {
            "applicability": applicability,
            "label": "pass",
            "reason_code": "rule_not_applicable",
        }

    if applicability == "unknown":
        return {
            "applicability": applicability,
            "label": "ambiguous",
            "missing_fields": missing_fields,
        }

    #  判断是否有多个未作废的标签编号
    if has_label_number_conflict(facts.get("package_labels", [])):
        return {
            "applicability": applicability,
            "label": "ambiguous",
            "reason_code": "label_number_conflict",
        }

    # 判断是否两份未作废证明的编号相同，但有效起始日或截止日不同
    if has_certificate_period_conflict(facts.get("certificates", [])):
        return {
            "applicability": applicability,
            "label": "ambiguous",
            "reason_code": "certificate_period_conflict",
        }

    # 从商家申报信息中获取商品型号。
    declared_model = metadata["declared_model"]

    # 从材料事实中获取商品标签上的材料编号。
    label_number = facts["label_number"]

    # 保留每项检查的结果，方便定位拒绝或不确定的原因。
    checks = {
        # 标签位置检查
        "label_location": check_label_location(
            task["rule_version"],
            metadata.get("package_longest_edge_mm"),
            facts["label_location"],
        ),
        # 标签字段检查
        "label_fields": check_label_fields(
            declared_model, facts["label_model"], label_number,
        ),
        # 证明有效期检查
        "certificate_period": check_certificate_period(
            parse_rule_date(task["review_date"]),
            facts["certificate_start"],
            facts["certificate_end"],
        ),
        # 证明关联检查
        "certificate_link": check_certificate_link(
            declared_model, label_number, facts["certificate_number"],
            facts["covered_models"],
        ),
    }

    # 在本节无材料冲突的案例中，已确认的违规优先于证据不足。
    if "violated" in checks.values():
        label = "reject"
    elif "unknown" in checks.values():
        label = "ambiguous"
    else:
        label = "pass"

    return {"applicability": applicability, "label": label, "checks": checks}




def check_b001_applicability(
    metadata: dict[str, object],
) -> tuple[Literal["applicable", "not_applicable", "unknown"], list[str]]:
    """根据商家申报的商品信息，判断该商品是否适用 B001 规则，并记录缺失的字段。"""

    required_values = {
        "market": "Q",
        "category": "桌面灯",
        "power_mode": "可充电",
    }

    missing_fields = []

    for field, expected in required_values.items():
        actual = metadata.get(field)

        # 先记下未知字段，继续检查其他条件是否明确不匹配。
        if actual is None:
            missing_fields.append(field)
        elif actual != expected:
            return "not_applicable", []

    if missing_fields:
        return "unknown", missing_fields

    return "applicable", []


def requires_outer_label(rule_version: str, longest_edge_mm: float) -> bool:
    # 用任务指定的版本查阈值。规则中的“不小于”对应 >=。
    threshold_mm = SMALL_PACKAGE_THRESHOLD_MM[rule_version]
    return longest_edge_mm >= threshold_mm


def check_label_location(
    rule_version: str,
    longest_edge_mm: float | None,
    label_location: Literal["outer_package", "fixed_tag_only", "unknown"],
) -> Literal["satisfied", "violated", "unknown"]:
    # 标签已经在外包装上，位置检查可以直接通过。
    if label_location == "outer_package":
        return "satisfied"

    # 看不清标签位置，或者核验附签时缺少申报尺寸，均无法确定结果。
    if label_location == "unknown" or longest_edge_mm is None:
        return "unknown"

    # 走到这里，实拍已确认标签只在固定连接到包装的附签上。
    # 如果规则要求使用外包装标签，这个附签就不满足位置要求。
    if requires_outer_label(rule_version, longest_edge_mm):
        return "violated"

    return "satisfied"


def normalize_model(value: str) -> str:
    """将英文规范化"""
    # NFKC 会统一常见的全角字母和数字，例如 ＥＤＵ-７５３ → EDU-753。
    value = unicodedata.normalize("NFKC", value).strip()
    value = value.replace(" ", "").replace("-", "")

    return "".join(
        char.lower() if unicodedata.name(char, "").startswith("LATIN ") else char
        for char in value
    )


def normalize_material_number(value: str) -> str:
    """将英文改成规范字符串"""
    return unicodedata.normalize("NFKC", value).strip()


def is_valid_material_number(value: str) -> bool:
    """判断材料编号的格式是否合法"""
    return re.fullmatch(r"QLAB-[0-9]{6}", normalize_material_number(value)) is not None


def check_label_fields(
    declared_model: str,
    label_model: str | FieldState,
    material_number: str | FieldState,
) -> Literal["satisfied", "violated", "unknown"]:
    """检查商品标签上的必填字段是否存在，以及字段内容是否符合规则要求"""
    if FieldState.MISSING in (label_model, material_number):
        return "violated"

    # 字段读得出来时才校验其值。已确认的违规优先于看不清。
    if isinstance(label_model, str):
        if normalize_model(label_model) != normalize_model(declared_model):
            return "violated"

    if isinstance(material_number, str):
        if not is_valid_material_number(material_number):
            return "violated"

    if FieldState.UNREADABLE in (label_model, material_number):
        return "unknown"

    return "satisfied"


def parse_rule_date(value: str) -> date:
    """判断日期是否合法"""
    value = unicodedata.normalize("NFKC", value).strip()
    parsed = date.fromisoformat(value)

    # 只接受规则要求的 YYYY-MM-DD，例如 2029-07-12。
    if parsed.isoformat() != value:
        raise ValueError("日期必须使用 YYYY-MM-DD")

    return parsed


def check_certificate_period(
    review_date: date,
    start_value: str | FieldState,
    end_value: str | FieldState,
) -> Literal["satisfied", "violated", "unknown"]:
    """判断任务指定的审核日期，是否落在证明的有效期内"""
    if FieldState.MISSING in (start_value, end_value):
        return "violated"

    try:
        start = parse_rule_date(start_value) if isinstance(start_value, str) else None
        end = parse_rule_date(end_value) if isinstance(end_value, str) else None
    except ValueError:
        return "violated"

    # 任一已知边界足以证明日期超限时，直接判定违规。
    if start is not None and review_date < start:
        return "violated"
    if end is not None and review_date > end:
        return "violated"

    if start is None or end is None:
        return "unknown"

    return "satisfied"


def check_certificate_link(
    declared_model: str,
    label_number: str | FieldState,
    certificate_number: str | FieldState,
    covered_models: list[str] | FieldState,
) -> Literal["satisfied", "violated", "unknown"]:
    """
    判断
    商品标签上的材料编号是否与证书上的材料编号一致。
    证书所覆盖的商品型号是否包含商家申报的商品型号。
    """
    if FieldState.MISSING in (label_number, certificate_number, covered_models):
        return "violated"

    if isinstance(label_number, str) and isinstance(certificate_number, str):
        if normalize_material_number(label_number) != normalize_material_number(
            certificate_number
        ):
            return "violated"

    if isinstance(covered_models, list):
        # 逐个比较完整型号。列表中匹配到任意一个，就满足覆盖要求。
        target_model = normalize_model(declared_model)
        if not any(normalize_model(model) == target_model for model in covered_models):
            return "violated"

    if FieldState.UNREADABLE in (label_number, certificate_number, covered_models):
        return "unknown"

    return "satisfied"
