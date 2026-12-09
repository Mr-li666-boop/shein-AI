import argparse
import base64
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from dotenv import dotenv_values
from b001 import FieldState, check_label_fields


def parse_label_field(field: object) -> str | FieldState:
    """校验视觉模型返回的单个字段是否合法，并将其转换为规则引擎需要的数据类型。"""
    if not isinstance(field, dict) or field.keys() != {"status", "value"}:
        raise ValueError("每个提取字段必须包含 status 和 value")

    status = field["status"]
    value = field["value"]

    if status == "read" and isinstance(value, str) and value.strip():
        return value

    # 缺失与不可读都要求 value 为 null，但映射成不同的规则状态。
    if status in ("missing", "unreadable") and value is None:
        return FieldState(status)

    raise ValueError("提取字段的 status 和 value 不匹配")


def request_vision_json(image_path: Path, prompt: str) -> object:
    """传入图片路径然后调用模型识别图片"""
    config = dotenv_values(Path(__file__).resolve().with_name(".env"))
    base_url = config.get("OPENAI_BASE_URL")
    api_key = config.get("OPENAI_API_KEY")
    model = config.get("O2_VISION_MODEL")

    if not base_url or not api_key or not model:
        raise ValueError(
            ".env 中需要填写 OPENAI_BASE_URL、OPENAI_API_KEY 和 O2_VISION_MODEL"
        )

    base_url = base_url.rstrip("/")

    # 将图片转换为 Base64 编码
    image_base64 = base64.b64encode(
        image_path.read_bytes()
    ).decode("ascii")

    image_url = f"data:image/png;base64,{image_base64}"

    # 构造视觉模型请求体
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": prompt,
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": image_url,
                        },
                    },
                ],
            }
        ],
        "response_format": {
            "type": "json_object",
        },
    }

    # 构造 HTTP 请求
    request = Request(
        url=f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    # 发送请求并解析响应
    with urlopen(request, timeout=120) as response:
        result = json.loads(response.read().decode("utf-8"))

    raw_content = result["choices"][0]["message"]["content"]

    return json.loads(raw_content)


def extract_label_fields(image_path: Path) -> dict[str, str | FieldState]:
    """提取包装上的信息"""
    prompt = (
        "查看包装图，从同一张标签提取型号、材料编号和标签所在位置。"
        "只返回 JSON 对象，顶层键为 model、material_number、label_location。"
        "model 和 material_number 都是包含 status 和 value 的对象。"
        "清楚读到时，status 填 read，value 原样抄录。"
        "检查范围完整清晰且确认没有该字段时，填 missing，value 填 null。"
        "遇到遮挡、模糊或无法确认时，填 unreadable，value 填 null。"
        "label_location 是字符串，标签印在或贴在外包装上填 outer_package；"
        "确认标签只出现在附签上，并能看见它固定连接到包装时填 fixed_tag_only；"
        "位置或连接关系无法确认时填 unknown。"
        "不要猜测，不要跨标签拼接，不要输出 Markdown 代码围栏。"
    )
    fields = request_vision_json(image_path, prompt)

    expected_keys = {"model", "material_number", "label_location"}
    if not isinstance(fields, dict) or fields.keys() != expected_keys:
        raise ValueError("模型必须返回 model、material_number 和 label_location")

    # 只接受 B001 位置检查函数已经支持的三种值。
    location = fields["label_location"]
    if location not in ("outer_package", "fixed_tag_only", "unknown"):
        raise ValueError("模型返回了无效的 label_location")

    return {
        "model": parse_label_field(fields["model"]),
        "material_number": parse_label_field(fields["material_number"]),
        "label_location": location,
    }



def parse_covered_models(field: object) -> list[str] | FieldState:
    """解析并校验视觉模型从证明文件中提取的覆盖型号列表，并将其转换为规则引擎能够使用的数据。"""
    if isinstance(field, dict) and field.keys() == {"status", "value"}:
        value = field["value"]
        if field["status"] == "read" and isinstance(value, list):
            if value and all(isinstance(model, str) and model.strip() for model in value):
                return value

    # 缺失和无法读全沿用标签字段的状态处理。
    state = parse_label_field(field)
    if isinstance(state, FieldState):
        return state

    raise ValueError("covered_models 在 read 状态下必须是非空型号列表")


def extract_certificate_fields(image_path: Path) -> dict[str, str | list[str] | FieldState]:
    """提取证明图的信息"""
    prompt = (
        "从这张证明图中提取四个字段："
        "certificate_number（材料编号）、covered_models（覆盖型号）、"
        "certificate_start（有效起始日）、certificate_end（有效截止日）。"
        "只返回 JSON 对象，每个字段包含 status 和 value。"
        "读到时 status 为 read，编号和日期原样抄录，覆盖型号返回字符串数组。"
        "只有图像完整清晰且确认字段缺失时才用 missing。"
        "看不清或覆盖列表无法读全时用 unreadable。"
        "missing 和 unreadable 的 value 为 null。不要猜测，不要输出代码围栏。"
    )
    fields = request_vision_json(image_path, prompt)

    expected_keys = {
        "certificate_number",
        "covered_models",
        "certificate_start",
        "certificate_end",
    }
    if not isinstance(fields, dict) or fields.keys() != expected_keys:
        raise ValueError("模型必须返回证明的四个字段")

    return {
        "certificate_number": parse_label_field(fields["certificate_number"]),
        "covered_models": parse_covered_models(fields["covered_models"]),
        "certificate_start": parse_label_field(fields["certificate_start"]),
        "certificate_end": parse_label_field(fields["certificate_end"]),
    }

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("image_path", type=Path)
    parser.add_argument("--declared-model")
    args = parser.parse_args()

    fields = extract_label_fields(args.image_path)


    # 枚举在命令行输出时显示为 missing 或 unreadable。
    print(json.dumps(fields, ensure_ascii=False, indent=2, default=lambda state: state.value))

    if args.declared_model is not None:
        result = check_label_fields(
            args.declared_model,
            fields["model"],
            fields["material_number"],
        )
        print(f"B001 标签字段检查：{result}")
