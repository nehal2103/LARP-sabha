"""Loads policies.yaml and matches its rules against facts. Never uses eval."""
import math
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .facts import FACTS
from .models import Risk
from .tools import TOOLS

DEFAULT_PATH = Path(__file__).with_name("policies.yaml")
OPS_FOR = {"number": {"eq", "ne", "gt", "in"}, "text": {"eq", "ne", "in"}, "flag": {"is_true"}}


class MissingFact(Exception):
    pass


class PolicyFileError(RuntimeError):
    pass


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _is_kind(value: Any, kind: str) -> bool:
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return isinstance(value, str)


class Condition(Strict):
    field: str
    op: Literal["eq", "ne", "gt", "in", "is_true"]
    value: Any = None

    def check(self, kind: str) -> None:
        if self.op not in OPS_FOR[kind]:
            raise ValueError(f"{self.op} can't be used on {self.field}")
        if self.op == "is_true":
            valid = self.value is None
        elif self.op == "in":
            valid = isinstance(self.value, list) and bool(self.value) and all(_is_kind(v, kind) for v in self.value)
        else:
            valid = _is_kind(self.value, kind)
        if not valid:
            raise ValueError(f"{self.field} {self.op} has an invalid value")

    def holds(self, facts: dict[str, Any]) -> bool:
        actual = facts[self.field]
        if self.op == "is_true":
            return actual is True
        exact = (lambda v: Decimal(str(v))) if isinstance(actual, Decimal) else (lambda v: v)
        if self.op == "in":
            return actual in [exact(v) for v in self.value]
        expected = exact(self.value)
        if self.op == "gt":
            return actual > expected
        return (actual == expected) == (self.op == "eq")


class Policy(Strict):
    id: str = Field(min_length=1)
    tool: str
    all: list[Condition] | None = Field(default=None, min_length=1)
    any: list[Condition] | None = Field(default=None, min_length=1)
    then: Literal["modify", "escalate", "reject"]
    edit: Literal["redact"] | None = None
    risk: Risk
    message: str = Field(min_length=1)
    suggestion: str | None = None  # a safer way to do it, added to the reason

    @model_validator(mode="after")
    def consistent(self):
        if self.tool not in FACTS:
            raise ValueError(f"no facts are defined for tool {self.tool}")
        if (self.all is None) == (self.any is None):
            raise ValueError("use exactly one of all and any")
        if (self.then == "modify") != (self.edit is not None):
            raise ValueError("edit must be set for modify, and only for modify")
        if self.edit == "redact" and self.tool != "send_email":
            raise ValueError("redact only works on send_email")
        for condition in self.all or self.any:
            if condition.field not in FACTS[self.tool]:
                raise ValueError(f"{self.tool} has no field {condition.field}")
            condition.check(FACTS[self.tool][condition.field].kind)
        return self

    def matches(self, facts: dict[str, Any]) -> bool:
        conditions = self.all or self.any
        known = [c.holds(facts) for c in conditions if c.field in facts]
        if self.any and True in known:
            return True
        if len(known) < len(conditions):
            raise MissingFact(self.id)  # never treat "don't know" as "no match"
        return all(known) if self.all else False


class PolicyFile(Strict):
    internal_domains: list[str]
    confidential_labels: list[str] = Field(min_length=1)
    internal_labels: list[str]
    open_labels: list[str]
    policies: list[Policy]

    @model_validator(mode="after")
    def complete(self):
        labels = self.confidential_labels + self.internal_labels + self.open_labels
        for value in self.internal_domains + labels:
            if not value or value != value.strip().lower():
                raise ValueError(f"domains and labels must be lowercase without spaces: {value!r}")
        if len(labels) != len(set(labels)):
            raise ValueError("each file label can only be listed once")
        ids = [p.id for p in self.policies]
        if len(ids) != len(set(ids)):
            raise ValueError("policy ids must be unique")
        uncovered = {n for n, t in TOOLS.items() if t.side_effect} - {p.tool for p in self.policies}
        if uncovered:
            raise ValueError(f"tools with side effects need a policy: {', '.join(sorted(uncovered))}")
        return self


class _Loader(yaml.SafeLoader):
    """safe_load, but a repeated key is an error instead of silently replacing the first."""

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=True) for k, _ in node.value]
        if len(keys) != len(set(keys)):
            raise yaml.YAMLError(f"repeated key{node.start_mark}")
        return super().construct_mapping(node, deep)


def load_policies(path: str | Path = DEFAULT_PATH) -> PolicyFile:
    try:
        with open(path, encoding="utf-8") as file:
            return PolicyFile.model_validate(yaml.load(file, Loader=_Loader))
    except (OSError, UnicodeError, TypeError, yaml.YAMLError, ValidationError) as error:
        raise PolicyFileError(f"The policy file {path} is invalid, so the gateway won't start.\n{error}") from error
