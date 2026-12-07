"""The two hard rules of ADR 0031, enforced by the token check itself and not by application logic:
`tenant_id` is REQUIRED for agency roles and FORBIDDEN for platform roles. A service token that could
carry a tenant could be scoped to one by mistake; an agency token that could say fbspl_reviewer could
promote to GLOBAL. Every cell of the matrix is tested."""

import pytest

from api.auth.claims import TokenRejected, parse_claims

AGENCY = ("agency_user", "agency_reviewer")
PLATFORM = ("fbspl_reviewer", "service")


def claims(role, **over):
    base = {"sub": "u1", "role": role}
    if role in AGENCY:
        base["tenant_id"] = "agy_acme"
    return {k: v for k, v in {**base, **over}.items() if v is not ...}


@pytest.mark.parametrize("role", AGENCY)
def test_an_agency_role_with_a_tenant_is_scoped_to_it(role):
    p = parse_claims(claims(role))
    assert (p.role, p.sub, p.tenant.tenant_id) == (role, "u1", "agy_acme")


@pytest.mark.parametrize("role", PLATFORM)
def test_a_platform_role_without_a_tenant_has_no_tenant(role):
    p = parse_claims(claims(role))
    assert (p.role, p.tenant) == (role, None)


@pytest.mark.parametrize("role", AGENCY)
@pytest.mark.parametrize("missing", [..., None, "", "  "])
def test_an_agency_role_without_a_usable_tenant_is_rejected(role, missing):
    c = claims(role, tenant_id=missing)
    with pytest.raises(TokenRejected) as e:
        parse_claims(c)
    assert e.value.status == 403


@pytest.mark.parametrize("role", PLATFORM)
@pytest.mark.parametrize("tenant", ["agy_acme", "GLOBAL", "", None])
def test_a_platform_role_may_not_carry_a_tenant_claim_at_all_even_an_empty_one(role, tenant):
    with pytest.raises(TokenRejected) as e:
        parse_claims(claims(role, tenant_id=tenant))
    assert e.value.status == 403


@pytest.mark.parametrize("role", AGENCY)
@pytest.mark.parametrize("tenant", ["GLOBAL", "global", "has space", "agy_x'; DROP", 7])
def test_global_and_malformed_tenants_are_rejected(role, tenant):
    with pytest.raises(TokenRejected):
        parse_claims(claims(role, tenant_id=tenant))


@pytest.mark.parametrize("role", ["reviewer", "admin", "AGENCY_USER", "", None, 3, ...])
def test_an_unknown_or_missing_role_is_rejected(role):
    c = {"sub": "u1", "tenant_id": "agy_acme"}
    if role is not ...:
        c["role"] = role
    with pytest.raises(TokenRejected):
        parse_claims(c)


@pytest.mark.parametrize("sub", [..., None, "", "  ", 5])
def test_a_token_must_say_who_the_user_is(sub):
    with pytest.raises(TokenRejected):
        parse_claims(claims("agency_user", sub=sub))


def test_business_unit_is_optional_and_must_be_text():
    assert parse_claims(claims("agency_user")).business_unit_id is None
    assert parse_claims(claims("agency_user", business_unit_id="bu-7")).business_unit_id == "bu-7"
    with pytest.raises(TokenRejected):
        parse_claims(claims("agency_user", business_unit_id=7))
