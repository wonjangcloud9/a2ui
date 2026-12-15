# Copyright 2024 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Strict Pydantic configuration shared by all builder models."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    PrivateAttr,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)
from typing_extensions import Self


_MISSING: Any = object()


def _is_key_included(name: str, include: Any, exclude: Any) -> bool:
    """Returns whether ``name`` survives Pydantic ``include`` / ``exclude`` filters."""
    if include is not None:
        if isinstance(include, Mapping):
            inc_val: Any = include.get(name)
            if name not in include or inc_val is False:
                return False
        elif name not in include:
            return False
    if exclude is not None:
        if isinstance(exclude, Mapping):
            if exclude.get(name) is True:
                return False
        elif name in exclude:
            return False
    return True


class PreservedExtraMixin(BaseModel):
    """Mixin retaining leniently parsed extra wire fields across mutations, copies, ``delattr``, and dumps."""

    _preserved_extra: dict[str, Any] = PrivateAttr(default_factory=dict)

    def __delattr__(self, item: str) -> None:
        super().__delattr__(item)
        if type(self).model_config.get("extra") != "allow":
            if item in self._preserved_extra:
                self._preserved_extra = {
                    k: v for k, v in self._preserved_extra.items() if k != item
                }

    @model_validator(mode="after")
    def _capture_preserved_extra(self) -> Self:
        """Retains extra wire fields parsed with ``extra='allow'`` across mutations."""
        if type(self).model_config.get("extra") == "allow":
            return self
        if self.model_extra is not None:
            self._preserved_extra = dict(self.model_extra)
        elif self._preserved_extra:
            # ``validate_assignment=True`` on ``extra='forbid'`` subclasses clears
            # ``__pydantic_extra__`` when a declared field is mutated; restore it.
            object.__setattr__(self, "__pydantic_extra__", dict(self._preserved_extra))
        return self

    def _append_preserved_extra(
        self, data: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        extras = (
            self.model_extra
            if type(self).model_config.get("extra") == "allow"
            else (
                self.model_extra
                if self.model_extra is not None
                else self._preserved_extra
            )
        )
        if extras:
            include = info.include
            exclude = info.exclude
            for extra_key, extra_val in extras.items():
                if extra_key in data:
                    continue
                if not _is_key_included(extra_key, include, exclude):
                    continue
                data[extra_key] = extra_val
        return data

    # Omit return annotation so Pydantic preserves each subclass's serialization JSON schema.
    @model_serializer(mode="wrap")
    def _serialize_preserved_extra(  # type: ignore[no-untyped-def]
        self,
        handler: SerializerFunctionWrapHandler,
        info: SerializationInfo,
    ):
        """Preserves leniently parsed extra fields (including ``None`` values) on dump."""
        return self._append_preserved_extra(handler(self), info)


class BuilderBaseModel(PreservedExtraMixin):
    """Base model configuring strict validation for builder components and nested items."""

    model_config = ConfigDict(
        extra="forbid",
        arbitrary_types_allowed=False,
        validate_by_name=True,
    )

    # Omit return annotation so Pydantic preserves each subclass's serialization JSON schema.
    @model_serializer(mode="wrap")
    def _preserve_required_none(  # type: ignore[no-untyped-def]
        self,
        handler: SerializerFunctionWrapHandler,
        info: SerializationInfo,
    ):
        """Preserves required nullable ``None`` values and leniently parsed extra fields."""
        data: dict[str, Any] = handler(self)
        if info.exclude_none:
            include = info.include
            exclude = info.exclude
            for name, field_info in type(self).model_fields.items():
                if not field_info.is_required() or field_info.exclude:
                    continue
                if info.exclude_unset and name not in self.model_fields_set:
                    continue
                if getattr(self, name, _MISSING) is not None:
                    continue
                if not _is_key_included(name, include, exclude):
                    continue
                key = (
                    (field_info.serialization_alias or field_info.alias or name)
                    if info.by_alias
                    else name
                )
                data[key] = None
        return self._append_preserved_extra(data, info)
