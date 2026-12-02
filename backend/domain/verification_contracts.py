from typing import Any, Optional

from pydantic import BaseModel, Field, model_validator

from domain.intake_contracts import Reading

_POSITIONS = ("bench", "corridor")
_READING_KEYS = {
    "bench": ("bench", "bench_reading", "bench_read", "stand", "rack"),
    "corridor": ("corridor", "corridor_reading", "corridor_read", "hall", "aisle"),
}
_CONTAINER_KEYS = (
    "readings", "group", "test_group", "testgroup", "recording_group",
    "recording", "session", "test_session", "supplement", "recheck", "pair",
)


def _as_reading_dict(value: Any) -> Optional[dict]:
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, dict):
        # 已经是 {pitch_hz, sustain_ms, level_db} 形态
        if {"pitch_hz", "sustain_ms", "level_db"} <= value.keys():
            return {k: value[k] for k in ("pitch_hz", "sustain_ms", "level_db")}
        # 可能是 {position: {...}} 之外的嵌套？交给上层
    return None


def _extract_pair(data: dict) -> dict:
    """把各种提交形态归一为 {"bench": Reading-dict, "corridor": Reading-dict}。"""
    pair: dict[str, Optional[dict]] = {"bench": None, "corridor": None}

    def take(position: str, raw: Any) -> None:
        if pair[position] is not None or raw is None:
            return
        reading = _as_reading_dict(raw)
        if reading is not None:
            pair[position] = reading

    # 1) 顶层位置键（含常见别名）
    for position, keys in _READING_KEYS.items():
        for key in keys:
            if key in data:
                take(position, data[key])
                break

    # 2) 容器键：readings / group / supplement ...
    for key in _CONTAINER_KEYS:
        container = data.get(key)
        if isinstance(container, dict):
            for position, keys in _READING_KEYS.items():
                for ckey in keys:
                    if ckey in container:
                        take(position, container[ckey])
                        break
            # 容器本身可能是 {position: reading}
            for position in _POSITIONS:
                if position in container:
                    take(position, container[position])
        elif isinstance(container, list):
            for item in container:
                if isinstance(item, dict) and item.get("position") in _POSITIONS:
                    take(item["position"], item)

    # 3) 扁平字段 bench_pitch_hz / corridor_level_db ...
    for position in _POSITIONS:
        prefix = f"{position}_"
        fields = {}
        for field in ("pitch_hz", "sustain_ms", "level_db"):
            if f"{prefix}{field}" in data:
                fields[field] = data[f"{prefix}{field}"]
        if len(fields) == 3:
            take(position, fields)

    return pair


class GroupIntake(BaseModel):
    """新增一个录测组（测次）：台架与走廊各一次。"""

    bench: Optional[Reading] = None
    corridor: Optional[Reading] = None
    note: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        pair = _extract_pair(data)
        if pair["bench"] is not None and normalized.get("bench") is None:
            normalized["bench"] = pair["bench"]
        if pair["corridor"] is not None and normalized.get("corridor") is None:
            normalized["corridor"] = pair["corridor"]
        return normalized

    def pair(self) -> tuple[Reading, Reading]:
        if self.bench is None or self.corridor is None:
            raise ValueError("A recording group requires both bench and corridor readings")
        return self.bench, self.corridor

    @model_validator(mode="after")
    def _require_complete_pair(self) -> "GroupIntake":
        if self.bench is None or self.corridor is None:
            raise ValueError("A recording group requires both bench and corridor readings")
        return self


class GroupCreate(GroupIntake):
    """顶层 POST /bell-test-groups 使用：serial 放在请求体里。"""

    serial: str = Field(min_length=3, max_length=32)


class VerificationSubmit(BaseModel):
    """补测与验档同时提交：可携带新一组录测，也可只对当前最新两组发起验档。"""

    serial: Optional[str] = Field(default=None, min_length=3, max_length=32)
    reference: Optional[str] = Field(default=None, min_length=3, max_length=32)
    bench: Optional[Reading] = None
    corridor: Optional[Reading] = None
    note: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="before")
    @classmethod
    def _normalize(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        if not normalized.get("reference"):
            normalized["reference"] = data.get("reference_code") or data.get("ref")
        if not normalized.get("serial"):
            normalized["serial"] = data.get("serial") or data.get("bell_serial") or data.get("bell")
        pair = _extract_pair(data)
        if pair["bench"] is not None and normalized.get("bench") is None:
            normalized["bench"] = pair["bench"]
        if pair["corridor"] is not None and normalized.get("corridor") is None:
            normalized["corridor"] = pair["corridor"]
        return normalized

    def has_supplement(self) -> bool:
        return self.bench is not None and self.corridor is not None

    @model_validator(mode="after")
    def _pair_both_or_none(self) -> "VerificationSubmit":
        if (self.bench is None) != (self.corridor is None):
            raise ValueError("bench and corridor readings must be submitted together")
        return self

    def pair(self) -> Optional[tuple[Reading, Reading]]:
        if self.has_supplement():
            return self.bench, self.corridor  # type: ignore[return-value]
        return None
