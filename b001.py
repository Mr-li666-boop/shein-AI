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


if __name__ == "__main__":
    # 模拟任务中的申报信息。尺寸来自 metadata。
    task = {
        "rule_version": "3.1",
        "metadata": {"package_longest_edge_mm": 90},
    }

    # 先手动录入材料事实，后面再接图片提取。
    # 当前商品的标签只位于固定连接到包装的附签上
    label_location = "fixed_tag_only"

    # 从审核任务的元数据中获取商品包装最长边的长度
    longest_edge_mm = task["metadata"]["package_longest_edge_mm"]

    # 保持尺寸和材料事实相同，只切换规则版本。
    for version in ("3.0", task["rule_version"]):
        result = check_label_location(version, longest_edge_mm, label_location)
        print(f"B001 {version}，{longest_edge_mm} mm：{result}")


    task["metadata"]["declared_model"] = "EDU-753"
    label = {
        "model": "edu 753",
        "material_number": "QLAB-753820",
    }

    declared_model = task["metadata"]["declared_model"]
    model_matches = normalize_model(label["model"]) == normalize_model(declared_model)
    number_is_valid = is_valid_material_number(label["material_number"])

    print(f"标签型号与申报一致：{model_matches}")
    print(f"材料编号格式正确：{number_is_valid}")

    print(check_label_fields("EDU-753", FieldState.MISSING, "QLAB-753826"))
    print(check_label_fields("EDU-753", FieldState.UNREADABLE, "QLAB-753826"))
    print(check_label_fields("EDU-753", FieldState.UNREADABLE, "QLAB-75382O"))
    print(check_label_fields("EDU-753", "edu 753", "QLAB-753826"))\


    task["review_date"] = "2029-07-12"
    review_date = parse_rule_date(task["review_date"])

    print(check_certificate_period(review_date, "2029-01-01", "2029-07-12"))
    print(check_certificate_period(review_date, "2029-01-01", "2029-07-11"))
    print(check_certificate_period(review_date, "2029-01-01", FieldState.UNREADABLE))

    print("-----------------------------------------------")

    print(check_certificate_link(
        "EDU-753", "QLAB-753826", "QLAB-753826", ["EDU-752", "edu 753"]
    ))
    print(check_certificate_link(
        "EDU-753", "QLAB-753826", "QLAB-753826", ["EDU-75*"]
    ))
    print(check_certificate_link(
        "EDU-753", "QLAB-753826", FieldState.UNREADABLE, ["EDU-753"]
    ))