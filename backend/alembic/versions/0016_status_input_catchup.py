"""개찰 상태: 입력일시로 다시 받기 (2026-11-30)

docs/decisions/2026-11-30-status-input-date.md

상태 수집을 개찰일시(inqryDiv=3)에서 입력일시(inqryDiv=1)로 바꿨다. 상태 백필(2026-11-25) 뒤
개찰 며칠 뒤에 입력된 결과(주로 협상 공고)는 빠져 있다. 커버리지 끝을 2026-11-24 00:00 KST로
되돌려 다음 증분(10분 타이머)이 그 뒤 입력분을 입력일시로 다시 받게 한다(덮어쓰기라 멱등).
스키마 변경 없음 — 이전 코드와 호환된다(§11.5).

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATCHUP_FROM = "2026-11-23 15:00:00+00"  # 2026-11-24 00:00 KST


def upgrade() -> None:
    op.execute(
        "UPDATE collector_coverage SET covered_to = "
        f"GREATEST(covered_from, LEAST(covered_to, TIMESTAMPTZ '{CATCHUP_FROM}')) "
        "WHERE source = 'status'"
    )


def downgrade() -> None:
    """되돌릴 것 없음(다시 받은 행은 그대로 두어도 맞다)."""
