from dataclasses import dataclass
from typing import Final, TypeAlias

from pydantic import BaseModel, ConfigDict, ValidationError


@dataclass(frozen=True, slots=True)
class BindTo:
    organization_id: str


@dataclass(frozen=True, slots=True)
class LeaveUnbound:
    pass


@dataclass(frozen=True, slots=True)
class NoOrganization:
    pass


@dataclass(frozen=True, slots=True)
class AmbiguousOrganization:
    pass


AccountOrganization: TypeAlias = BindTo | LeaveUnbound | NoOrganization | AmbiguousOrganization


class _AccountOriginMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")
    account_origin: str | None = None


class _AccountOriginUser(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", from_attributes=True)
    metadata: _AccountOriginMetadata | None = None


def account_origin_of(user_row: object) -> str | None:
    try:
        metadata: Final = _AccountOriginUser.model_validate(user_row, from_attributes=True).metadata
    except ValidationError:
        return None
    return metadata.account_origin if metadata is not None else None


def resolve_account_organization(
    membership_org_ids: tuple[str, ...], account_origin: str | None
) -> AccountOrganization:
    match membership_org_ids:
        case (organization_id,):
            return BindTo(organization_id=organization_id)
        case () if account_origin is not None:
            return NoOrganization()
        case ():
            return LeaveUnbound()
        case _:
            return AmbiguousOrganization()
