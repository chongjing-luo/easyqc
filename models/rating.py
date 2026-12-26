from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


class _ModuleLike(Protocol):
    name: str
    rater: str | None
    easyqcid: str | None
    scores: dict[str, Any]
    tags: dict[str, Any]
    notes: str | None
    time: datetime | None
    code_exe: dict[str, str] | None

    def to_legacy_dict(self) -> dict[str, Any]: ...


def _from_isoformat(value: str) -> datetime:
    """解析 ISO 8601 时间戳；末尾的 ``Z``/``z``（UTC）按 ``+00:00`` 解析。"""
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        # Python 3.10 的 fromisoformat 不认 Z；换成 +00:00 再解析一次。
        if value[-1] not in "Zz":
            raise
    parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    # 只有日期的串（如 "2026-12-17Z"）换掉 Z 之后，3.10 会把 + 当成日期与时刻
    # 之间的分隔符，读成无时区的午夜。带 Z 的串必须读出带时区的时间。
    if parsed.tzinfo is None:
        raise ValueError(f"invalid isoformat string: {value!r}")
    return parsed


def _to_local_naive(value: datetime) -> datetime:
    """带时区的时间换算成本地无时区时间；无时区的原样返回。"""
    if value.utcoffset() is None:
        return value
    try:
        return value.astimezone().replace(tzinfo=None)
    except OverflowError as exc:
        # 调用方把 ValueError 当作读不了的时间值上报（core/module_repository.py、
        # core/rating_service.py）；本地日历里没有这个时刻时按同一种错误报。
        raise ValueError(
            f"time is out of range in the local time zone: {value.isoformat()}"
        ) from exc


def _parse_datetime(value: str | datetime | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = _from_isoformat(value)
    except ValueError:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    # 应用自己写出的时间（datetime.now()）是本地无时区时间；外部工具写的带 Z 或
    # 偏移的时间戳换算到同一口径，否则下次保存时偏移会被静默丢掉。
    return _to_local_naive(parsed)


def _format_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _to_local_naive(value).strftime("%Y-%m-%d %H:%M:%S")


def _parse_tag_value(value: Any) -> bool:
    if type(value) is not bool:
        raise ValueError("rating tag value must be a JSON Boolean")
    return value


@dataclass
class Rating:
    module_name: str
    rater: str
    easyqcid: str
    scores: dict[str, Any]
    tags: dict[str, bool]
    notes: str | None = None
    time: datetime | None = None
    code_exe: dict[str, str] | None = None
    # How the item was looked at when it was rated (see QcWorkflowService);
    # not the module's present configuration, which is in ``module_payload``.
    viewer_record: dict[str, Any] | None = None
    easyqc_version: str | None = None
    module_payload: dict[str, Any] | None = None

    @property
    def filename(self) -> str:
        """Stable basename; Core validates identities and complete paths."""

        return f"{self.module_name}-{self.rater}-{self.easyqcid}.json"

    @property
    def is_unrated(self) -> bool:
        """Whether a module with scores was left as it opens: nothing chosen,
        ticked or noted. Tags alone say something unticked too ("no problem")."""

        return (
            bool(self.scores)
            and all(value in (None, "") for value in self.scores.values())
            and not any(self.tags.values())
            and not str(self.notes or "").strip()
        )

    @classmethod
    def from_module(cls, module: _ModuleLike) -> "Rating":
        return cls(
            module_name=module.name,
            rater=module.rater or "",
            easyqcid=module.easyqcid or "",
            scores={key: score.value for key, score in module.scores.items()},
            tags={key: tag.value for key, tag in module.tags.items()},
            notes=module.notes,
            time=module.time,
            code_exe=module.code_exe,
            module_payload=module.to_legacy_dict(),
        )

    @classmethod
    def from_legacy_dict(cls, data: dict[str, Any]) -> "Rating":
        for key in ("name", "rater", "easyqcid"):
            if key not in data:
                raise ValueError(f"评分文件缺少 {key}")
        for key in ("scores", "tags"):
            if not isinstance(data.get(key, {}), dict):
                raise ValueError(f"评分文件的 {key} 必须是对象")
        for key in ("notes", "time"):
            if not isinstance(data.get(key), (str, datetime, type(None))):
                raise ValueError(f"评分文件的 {key} 必须是文本")
        return cls(
            module_name=data["name"],
            rater=data["rater"],
            easyqcid=data["easyqcid"],
            scores={
                str(key): value.get("value") if isinstance(value, dict) else value
                for key, value in data.get("scores", {}).items()
            },
            tags={
                str(key): _parse_tag_value(
                    value.get("value", False)
                    if isinstance(value, dict)
                    else value
                )
                for key, value in data.get("tags", {}).items()
            },
            notes=data.get("notes"),
            time=_parse_datetime(data.get("time")),
            code_exe={str(key): value for key, value in data.get("code_exe", {}).items()}
            if isinstance(data.get("code_exe"), dict)
            else data.get("code_exe"),
            viewer_record=deepcopy(data["viewer_record"])
            if isinstance(data.get("viewer_record"), dict)
            else None,
            easyqc_version=data["easyqc_version"]
            if isinstance(data.get("easyqc_version"), str)
            else None,
            module_payload=data.copy(),
        )

    def to_legacy_dict(
        self,
        legacy_module: _ModuleLike | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if legacy_module is None:
            data = dict(self.module_payload) if self.module_payload else {}
        elif isinstance(legacy_module, dict):
            data = dict(legacy_module)
        else:
            to_legacy_dict = getattr(legacy_module, "to_legacy_dict", None)
            if not callable(to_legacy_dict):
                raise TypeError("legacy_module must be a mapping or typed module")
            converted = to_legacy_dict()
            if not isinstance(converted, dict):
                raise TypeError("typed module legacy payload must be a mapping")
            data = converted.copy()

        # 下面会原地改写三层：顶层、scores / tags、它们的每一项。只拷贝这三层：调用方传入
        # 的字典与自带的快照不能被改；而加载路径上每个评分文件要调用两次，深拷贝整个模块
        # （含命令组）比这贵二十多倍。
        for section in ("scores", "tags"):
            entries = data.get(section)
            if isinstance(entries, dict):
                data[section] = {
                    key: dict(entry) if isinstance(entry, dict) else entry
                    for key, entry in entries.items()
                }

        data["name"] = self.module_name
        data["rater"] = self.rater
        data["easyqcid"] = self.easyqcid
        data["notes"] = self.notes
        data["time"] = _format_datetime(self.time)
        data["code_exe"] = self.code_exe
        # Older files have neither; they are not given an empty one.
        for key in ("viewer_record", "easyqc_version"):
            value = getattr(self, key)
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        data.setdefault("scores", {})
        data.setdefault("tags", {})

        for key, value in self.scores.items():
            data["scores"].setdefault(key, {})
            if isinstance(data["scores"][key], dict):
                data["scores"][key]["value"] = value
            else:
                data["scores"][key] = value

        for key, value in self.tags.items():
            data["tags"].setdefault(key, {})
            if isinstance(data["tags"][key], dict):
                data["tags"][key]["value"] = value
            else:
                data["tags"][key] = value

        return data

    def apply_to_module(self, module: _ModuleLike) -> None:
        module.easyqcid = self.easyqcid
        module.rater = self.rater
        module.notes = self.notes
        module.time = self.time
        module.code_exe = self.code_exe

        for key, value in self.scores.items():
            if key in module.scores:
                # 评分值是整数（不含布尔值）时按文本写进模块，与 Score.from_legacy_dict
                # 同一条规则：质控窗口按值本身查选项按钮，整数查不到。两个模块不互相
                # import，所以各写一份。
                module.scores[key].value = (
                    str(value)
                    if isinstance(value, int) and not isinstance(value, bool)
                    else value
                )
        for key, value in self.tags.items():
            if key in module.tags:
                module.tags[key].value = value

__all__ = ["Rating"]
