import unittest

from b001 import FieldState, audit_b001
import json
from pathlib import Path

from materials import resolve_material_path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
AUDIT_INPUT_PATH = (
        PROJECT_ROOT
        / "O2_AI商品审核官_资料包"
        / "03_公开开发集"
        / "inputs"
        / "audit_inputs.jsonl"
    )


def load_public_task(audit_unit_id: str) -> dict:
    # 从 test/test_b001.py 向上找到 O2 根目录。

    with AUDIT_INPUT_PATH.open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue

            task = json.loads(line)
            if task["audit_unit_id"] == audit_unit_id:
                return task

    raise ValueError(f"公开开发集找不到任务：{audit_unit_id}")



class TestB001(unittest.TestCase):
    def setUp(self):
        # 每个测试开始前，重新创建一份 90 mm 固定附签案例。
        self.task = {
            "rule_version": "3.0",
            "review_date": "2029-07-12",
            "metadata": {
                "market": "Q",
                "category": "桌面灯",
                "power_mode": "可充电",
                "declared_model": "EDU-753",
                "package_longest_edge_mm": 90,
            },
        }
        self.facts = {
            "label_location": "fixed_tag_only",
            "label_model": "EDU-753",
            "label_number": "QLAB-753826",
            "certificate_number": "QLAB-753826",
            "covered_models": ["EDU-753"],
            "certificate_start": "2029-01-01",
            "certificate_end": "2029-07-12",
        }

    def test_fixed_tag_depends_on_rule_version(self):
        result_30 = audit_b001(self.task, self.facts)
        result_31 = audit_b001({**self.task, "rule_version": "3.1"}, self.facts)

        self.assertEqual(result_30["label"], "pass")
        self.assertEqual(result_31["label"], "reject")
        self.assertEqual(result_31["checks"]["label_location"], "violated")

    def test_unreadable_end_date(self):
        self.facts["certificate_end"] = FieldState.UNREADABLE

        result = audit_b001(self.task, self.facts)

        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["checks"]["certificate_period"], "unknown")

    def test_label_conflict_takes_priority(self):
        # 3.1 本来会因附签位置违规而拒绝，用它验证冲突是否优先。
        self.task["rule_version"] = "3.1"
        labels = [
            {"material_number": "QLAB-753826", "is_void": False},
            {"material_number": "QLAB-753827", "is_void": False},
        ]
        self.facts["package_labels"] = labels

        result = audit_b001(self.task, self.facts)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["reason_code"], "label_number_conflict")

        labels[1]["is_void"] = True
        self.assertEqual(audit_b001(self.task, self.facts)["label"], "reject")

    def test_certificate_conflict_takes_priority(self):
        self.task["rule_version"] = "3.1"
        first = {
            "material_number": "QLAB-753826",
            "start": "2029-01-01",
            "end": "2029-07-12",
            "is_void": False,
        }
        second = {**first, "end": "2029-08-12"}
        self.facts["certificates"] = [first, second]

        result = audit_b001(self.task, self.facts)
        self.assertEqual(result["label"], "ambiguous")
        self.assertEqual(result["reason_code"], "certificate_period_conflict")

        second["is_void"] = True
        self.assertEqual(audit_b001(self.task, self.facts)["label"], "reject")


    def test_public_fixed_tag_cases(self):
        # 键是公开任务 ID，值是逐例讲解给出的预期结论。
        cases = {
            "u463143f504a9b3bb8fb5fb712fd216b5": "pass",
            "uacad3509c7458635ad08e059c417da11": "reject",
        }

        for audit_unit_id, expected_label in cases.items():
            with self.subTest(audit_unit_id=audit_unit_id):
                task = load_public_task(audit_unit_id)
                result = audit_b001(task, self.facts)

                self.assertEqual(result["applicability"], "applicable")
                self.assertEqual(result["label"], expected_label)


    def test_public_material_images_are_readable(self):
        task = load_public_task("uacad3509c7458635ad08e059c417da11")

        self.assertCountEqual(
            [material["role"] for material in task["materials"]],
            ["package_photos", "certificate_pages"],
        )

        for material in task["materials"]:
            with self.subTest(material_id=material["material_id"]):
                path = resolve_material_path(
                    AUDIT_INPUT_PATH, material["relative_path"]
                )

                # 读取 PNG 文件头，确认实际打开了图片。
                with path.open("rb") as file:
                    self.assertEqual(file.read(8), b"\x89PNG\r\n\x1a\n")