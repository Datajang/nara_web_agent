"""개인 계층 (user_id 있음). SPEC §4. 인증 로직은 P2."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, pk, ts_now


def _ts() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True))


def _user_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


class Team(Base):
    """회원이 만드는 팀 (P6). 초대 코드를 아는 회원이 들어온다. 관리자는 관여하지 않는다."""

    __tablename__ = "teams"

    id: Mapped[int] = pk()
    name: Mapped[str] = mapped_column(Text)
    invite_code: Mapped[str] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = ts_now()
    updated_at: Mapped[datetime] = ts_now()


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('member','admin')", name="role"),
        CheckConstraint(
            "status IN ('pending_verification','pending_approval','active','disabled')",
            name="status",
        ),
        CheckConstraint("team_role IS NULL OR team_role IN ('owner','member')", name="team_role"),
        CheckConstraint("(team_id IS NULL) = (team_role IS NULL)", name="team_pair"),
    )

    id: Mapped[int] = pk()
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text, server_default="")
    role: Mapped[str] = mapped_column(Text, server_default="member")
    status: Mapped[str] = mapped_column(Text, server_default="pending_verification")
    email_verified_at: Mapped[datetime | None] = _ts()
    last_login_at: Mapped[datetime | None] = _ts()
    created_at: Mapped[datetime] = ts_now()
    # P6: 열 하나라 한 계정은 한 팀에만 속한다
    team_id: Mapped[int | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), index=True
    )
    team_role: Mapped[str | None] = mapped_column(Text)
    team_joined_at: Mapped[datetime | None] = _ts()
    interest_keywords: Mapped[list[Any]] = mapped_column(server_default=text("'[]'::jsonb"))
    feed_include_small: Mapped[bool] = mapped_column(
        Boolean, server_default="false"
    )  # 관심 공고 1억 미만도
    # 북마크한 공고의 결과 메일 전체 스위치 (2026-11-25, 결과 메일 설계)
    result_mail: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # /me 응답에 팀 이름이 필요하다. 사용자를 읽을 때 함께 읽는다(비동기 지연 로딩 금지)
    team: Mapped[Team | None] = relationship(lazy="joined")


class LoginFailure(Base):
    """로그인 실패 횟수와 잠금 (§9.2-4). 계정 존재 여부가 응답에 드러나지 않도록
    users가 아니라 정규화한 이메일의 sha256으로 센다 (P2 결정, users.failed_login_count 대체)."""

    __tablename__ = "login_failures"

    email_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, server_default="0")
    locked_until: Mapped[datetime | None] = _ts()
    updated_at: Mapped[datetime] = ts_now()


class EmailToken(Base):
    __tablename__ = "email_tokens"
    __table_args__ = (CheckConstraint("purpose IN ('verify','reset')", name="purpose"),)

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    purpose: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = _ts()


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    family_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rotated_at: Mapped[datetime | None] = _ts()
    revoked_at: Mapped[datetime | None] = _ts()
    created_at: Mapped[datetime] = ts_now()
    user_agent: Mapped[str | None] = mapped_column(Text)


class Profile(Base):
    """개인 프로필(user_id) 또는 팀 프로필(team_id, P6). 둘 중 정확히 하나만 값."""

    __tablename__ = "profiles"
    __table_args__ = (CheckConstraint("(user_id IS NULL) <> (team_id IS NULL)", name="owner"),)

    id: Mapped[int] = pk()
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    team_id: Mapped[int | None] = mapped_column(
        ForeignKey("teams.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default="")
    keywords: Mapped[list[Any]] = mapped_column(server_default=text("'[]'::jsonb"))
    profile_hash: Mapped[str] = mapped_column(Text)
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime] = ts_now()
    updated_at: Mapped[datetime] = ts_now()

    @property
    def scope(self) -> str:
        return "team" if self.team_id is not None else "personal"


class SearchRun(Base):
    __tablename__ = "search_runs"
    __table_args__ = (
        CheckConstraint("kind IN ('search','recommend')", name="kind"),
        Index("ix_search_runs_user_created", "user_id", text("created_at DESC")),
    )

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("profiles.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(Text)
    query: Mapped[dict[str, Any]]
    result_count: Mapped[int] = mapped_column(Integer)
    data_as_of: Mapped[datetime | None] = _ts()
    cache_hit: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = ts_now()


class SearchRunItem(Base):
    __tablename__ = "search_run_items"
    __table_args__ = (PrimaryKeyConstraint("run_id", "bid_id"),)

    run_id: Mapped[int] = mapped_column(ForeignKey("search_runs.id", ondelete="CASCADE"))
    bid_id: Mapped[int] = mapped_column(ForeignKey("bids.id", ondelete="CASCADE"))
    rank: Mapped[int] = mapped_column(Integer)
    score: Mapped[int | None] = mapped_column(SmallInteger)
    reason: Mapped[str | None] = mapped_column(Text)


class UserAnalysis(Base):
    __tablename__ = "user_analyses"
    __table_args__ = (UniqueConstraint("user_id", "analysis_id"),)

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    analysis_id: Mapped[int] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"))
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("profiles.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = ts_now()


class Bookmark(Base):
    __tablename__ = "bookmarks"
    __table_args__ = (
        UniqueConstraint("user_id", "bid_id"),
        Index("ix_bookmarks_user_created", "user_id", text("created_at DESC")),
    )

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    bid_id: Mapped[int] = mapped_column(ForeignKey("bids.id", ondelete="CASCADE"))
    analysis_id: Mapped[int | None] = mapped_column(ForeignKey("analyses.id", ondelete="SET NULL"))
    note: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = ts_now()
    notify_result: Mapped[bool] = mapped_column(Boolean, server_default="true")  # 결과 메일


class BidResultMail(Base):
    """결과 메일 발송 대기열 (사람·공고·단계마다 한 줄, 2026-11-25).

    감지 때 받을 사람을 정해 pending으로 넣고, 보내면 sent. 실패는 attempts를 올려 다음 실행에서
    다시 보내고 MAX_ATTEMPTS번이면 failed. 보내기 전에 알림을 끄면 cancelled.
    """

    __tablename__ = "bid_result_mails"
    __table_args__ = (
        UniqueConstraint("user_id", "bid_id", "stage"),
        CheckConstraint("stage IN ('opened','final','renotice','notice')", name="stage"),
        CheckConstraint("status IN ('pending','sent','failed','cancelled')", name="status"),
        Index("ix_bid_result_mails_pending", "id", postgresql_where=text("status = 'pending'")),
    )

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    bid_id: Mapped[int] = mapped_column(ForeignKey("bids.id", ondelete="CASCADE"))
    stage: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = ts_now()
    sent_at: Mapped[datetime | None] = _ts()


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_user_updated", "user_id", text("updated_at DESC")),)

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("profiles.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = ts_now()
    updated_at: Mapped[datetime] = ts_now()


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant','tool')", name="role"),
        Index("ix_messages_conversation_id_id", "conversation_id", "id"),
    )

    id: Mapped[int] = pk()
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    parts: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = ts_now()


class UsageLog(Base):
    __tablename__ = "usage_logs"
    __table_args__ = (
        CheckConstraint(
            "event IN ('search','recommend','analyze','assistant_turn','collector',"
            "'company_search','competition','compare_explain')",
            name="event",
        ),
        Index("ix_usage_logs_created_at", "created_at"),
    )

    id: Mapped[int] = pk()
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    event: Mapped[str] = mapped_column(Text)
    cache: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"))
    g2b_calls: Mapped[int] = mapped_column(Integer, server_default="0")
    llm_calls: Mapped[int] = mapped_column(Integer, server_default="0")
    prompt_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    completion_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    duration_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = ts_now()


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (
        CheckConstraint(
            "target_type IN ('analysis','assistant_message','search_run')", name="target_type"
        ),
        CheckConstraint("rating IN (-1, 1)", name="rating"),
        CheckConstraint(
            "reason IS NULL OR reason IN ('wrong','missing','irrelevant','too_long','other')",
            name="reason",
        ),
        CheckConstraint("reason IS NULL OR rating = -1", name="reason_only_down"),
    )

    id: Mapped[int] = pk()
    user_id: Mapped[int] = _user_fk()
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[int] = mapped_column(BigInteger)
    rating: Mapped[int] = mapped_column(SmallInteger)
    reason: Mapped[str | None] = mapped_column(Text)  # §12.7 사유 코드 (👎만)
    comment: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)  # 대상이 만들어질 때의 모델 ID
    prompt_version: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
