"""اختبارات حجب البيانات الشخصية."""

import pytest

from pii import has_pii, redact


@pytest.mark.parametrize("secret", [
    "2451093776",                        # إقامة/هوية
    "0555 012 934",                      # جوال بمسافات
    "+966 555012934",                    # جوال دولي
    "SA44 2000 0001 2345 6789 1234",     # IBAN بمسافات
    "SA4420000001234567891234",          # IBAN متصل
])
def test_identifiers_are_redacted(secret):
    out = redact(f"my details: {secret} thanks")
    assert secret not in out and "REDACTED" in out


@pytest.mark.parametrize("safe", [
    "reem.saad@nawagroup.com", "INC-4001", "panel code 13.20", "asset NG-LT-1026",
    "50 GB", "ninety days",
])
def test_work_details_are_kept(safe):
    assert redact(safe) == safe and not has_pii(safe)
