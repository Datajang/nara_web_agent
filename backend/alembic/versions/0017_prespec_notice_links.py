"""사전규격 → 본공고 알림 (2026-12-14)

docs/superpowers/specs/2026-12-14-prespec-notice-mail-design.md

- prespec_notice_links: 북마크된 사전규격마다 찾은 본공고(한 번만).
  by_title = 번호 없이 사업명·기관으로 찾음
- bid_result_mails.stage에 'notice'(본공고가 올라왔어요, bid_id = 사전규격)
- 새 표·CHECK 넓힘이라 이전 코드와 호환된다(§11.5)

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)
CK = "ck_bid_result_mails_stage"


def upgrade() -> None:
    op.create_table(
        "prespec_notice_links",
        sa.Column("prespec_bid_id", sa.BigInteger(), nullable=False),
        sa.Column("notice_bid_id", sa.BigInteger(), nullable=False),
        sa.Column("found_at", TS, nullable=False),
        sa.Column("by_title", sa.Boolean(), server_default="false", nullable=False),
        sa.ForeignKeyConstraint(
            ["prespec_bid_id"],
            ["bids.id"],
            name=op.f("fk_prespec_notice_links_prespec_bid_id_bids"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["notice_bid_id"],
            ["bids.id"],
            name=op.f("fk_prespec_notice_links_notice_bid_id_bids"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("prespec_bid_id", name=op.f("pk_prespec_notice_links")),
    )
    op.drop_constraint(op.f(CK), "bid_result_mails", type_="check")
    op.create_check_constraint(
        op.f(CK), "bid_result_mails", "stage IN ('opened','final','renotice','notice')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM bid_result_mails WHERE stage = 'notice'")
    op.drop_constraint(op.f(CK), "bid_result_mails", type_="check")
    op.create_check_constraint(
        op.f(CK), "bid_result_mails", "stage IN ('opened','final','renotice')"
    )
    op.drop_table("prespec_notice_links")
