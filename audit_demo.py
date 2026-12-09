import argparse
import json
from pathlib import Path

from materials import resolve_material_path
from vision import extract_certificate_fields, extract_label_fields
from b001 import FieldState, audit_b001, check_b001_applicability


LABEL_LOCATIONS = {
    "outer_package": "标签印贴在外包装上",
    "fixed_tag_only": "标签仅出现在与包装固定连接的附签上",
    "unknown": "标签位置或固定连接关系无法确认",
}


def load_task(input_path: Path, audit_unit_id: str) -> dict:
    with input_path.open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue

            task = json.loads(line)
            if task["audit_unit_id"] == audit_unit_id:
                return task

    raise ValueError(f"找不到审核任务：{audit_unit_id}")


def find_one_material(task: dict, role: str) -> dict:
    matches = [
        material for material in task["materials"]
        if material["role"] == role
    ]

    # 本次演示要求每个角色恰好有一张图，避免多张图时随便取第一张。
    if len(matches) != 1:
        raise ValueError(f"演示要求恰好有一份 {role}，实际找到 {len(matches)} 份")

    return matches[0]


def describe_field(value: str | list[str] | FieldState) -> str:
    if value is FieldState.MISSING:
        return "确认缺失"
    if value is FieldState.UNREADABLE:
        return "无法读清"
    if isinstance(value, list):
        return "、".join(value)
    return value


def audit_from_images(input_path: Path, task: dict) -> dict:
    if task["rule_id"] != "B001":
        raise ValueError("本演示只接收 B001 任务")

    # 只靠申报信息就能得出结论时，直接交给规则引擎返回。
    applicability, _ = check_b001_applicability(task["metadata"])
    if applicability != "applicable":
        return audit_b001(task, {})

    package = find_one_material(task, "package_photos")
    proof = find_one_material(task, "certificate_pages")
    package_path = resolve_material_path(input_path, package["relative_path"])
    certificate_path = resolve_material_path(input_path, proof["relative_path"])

    label = extract_label_fields(package_path)
    certificate = extract_certificate_fields(certificate_path)

    # 把视觉提取字段转换为 audit_b001 接收的字段名。
    facts = {
        "label_location": label["label_location"],
        "label_model": label["model"],
        "label_number": label["material_number"],
        **certificate,
    }

    result = audit_b001(task, facts)
    # 证据使用实际送入模型的材料 ID 和页码。
    result["evidence"] = [
        {
            "material_id": package["material_id"],
            "page_index": package["page_index"],
            "fact": (
                f'{LABEL_LOCATIONS[facts["label_location"]]}。'
                f'型号：{describe_field(facts["label_model"])}。'
                f'材料编号：{describe_field(facts["label_number"])}。'
            ),
        },
        {
            "material_id": proof["material_id"],
            "page_index": proof["page_index"],
            "fact": (
                f'材料编号：{describe_field(facts["certificate_number"])}。'
                f'覆盖型号：{describe_field(facts["covered_models"])}。'
                f'有效起始日：{describe_field(facts["certificate_start"])}。'
                f'有效截止日：{describe_field(facts["certificate_end"])}。'
            ),
        },
    ]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input_path", type=Path)
    parser.add_argument("audit_unit_id")
    args = parser.parse_args()

    task = load_task(args.input_path, args.audit_unit_id)
    result = audit_from_images(args.input_path, task)
    print(json.dumps(result, ensure_ascii=False, indent=2))
