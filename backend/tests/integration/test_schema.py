"""마이그레이션과 모델이 어긋나지 않는다 (규칙 5: DB 변경은 Alembic으로만)."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db.base import Base


async def test_migrations_match_models(db):
    def diff(conn):
        return compare_metadata(MigrationContext.configure(conn), Base.metadata)

    async with db.engine.connect() as conn:
        assert await conn.run_sync(diff) == []


async def test_0016_pulls_status_coverage_back_for_catchup(db):
    """개찰 상태 커버리지 끝만 2026-11-24 00:00 KST로 되돌린다(입력일시로 다시 받기)."""
    import importlib.util
    from datetime import UTC, datetime
    from pathlib import Path

    from alembic.operations import Operations
    from sqlalchemy import insert, select

    from app.db.models import CollectorCoverage

    path = Path(__file__).parents[2] / "alembic" / "versions" / "0016_status_input_catchup.py"
    spec = importlib.util.spec_from_file_location("m0016", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    old, late = datetime(2020, 11, 23, tzinfo=UTC), datetime(2026, 11, 30, 6, tzinfo=UTC)
    rows = [
        {"source": "status", "covered_from": old, "covered_to": late},
        {"source": "awards", "covered_from": old, "covered_to": late},
    ]

    def upgrade(conn):
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()

    async with db.engine.begin() as conn:
        await conn.execute(insert(CollectorCoverage), rows)
        await conn.run_sync(upgrade)
        res = await conn.execute(select(CollectorCoverage.source, CollectorCoverage.covered_to))
        got = {source: to for source, to in res.all()}
    assert got == {"status": datetime(2026, 11, 23, 15, tzinfo=UTC), "awards": late}
