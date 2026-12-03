"""后台错误日志保留策略：只清过期数据，并由本地调度主进程自动注册。"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import ap_scheduler
from app.modules.monitor.error_log import service
from app.modules.monitor.error_log.model import ErrorLogModel
from app.modules.task.cronjob.job.service import JobService


async def test_cleanup_is_batched_and_keeps_cutoff_and_newer_logs(monkeypatch):
    now = datetime(2026, 12, 3, tzinfo=UTC)
    cutoff = now - timedelta(days=30)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is UTC
            return now

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine)
    monkeypatch.setattr(service, "async_db_session", sessions)
    monkeypatch.setattr(service, "datetime", Clock)
    monkeypatch.setattr(service, "_CLEANUP_BATCH_SIZE", 2)
    monkeypatch.setattr(service, "_CLEANUP_MAX_BATCHES", 2)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(ErrorLogModel.__table__.create)
        async with sessions.begin() as session:
            session.add_all([
                ErrorLogModel(message=f"expired-{days}", created_time=cutoff - timedelta(days=days))
                for days in range(1, 6)
            ] + [ErrorLogModel(message="boundary", created_time=cutoff), ErrorLogModel(message="recent", created_time=now)])

        assert await service.cleanup_expired_error_logs(30) == {"days": 30, "error_deleted": 4}
        async with sessions() as session:
            assert set(await session.scalars(select(ErrorLogModel.message))) == {"expired-1", "boundary", "recent"}
        assert await service.cleanup_expired_error_logs(30) == {"days": 30, "error_deleted": 1}
        assert await service.cleanup_expired_error_logs(30) == {"days": 30, "error_deleted": 0}
        async with sessions() as session:
            assert set(await session.scalars(select(ErrorLogModel.message))) == {"boundary", "recent"}
    finally:
        await engine.dispose()


async def test_disabled_cleanup_does_not_open_database(monkeypatch):
    def unexpected_session():
        raise AssertionError("retention is disabled")

    monkeypatch.setattr(service, "async_db_session", unexpected_session)
    monkeypatch.setattr(service.settings, "ERROR_LOG_RETENTION_DAYS", 0)
    assert await service.run_error_log_cleanup() == {"days": 0, "error_deleted": 0}
    with pytest.raises(ValueError):
        await service.cleanup_expired_error_logs(-1)


@pytest.mark.parametrize("days", [0, 45])
async def test_scheduler_registers_daily_job_only_when_enabled(monkeypatch, days):
    scheduler = AsyncIOScheduler(jobstores={"memory": MemoryJobStore()}, timezone="Asia/Shanghai")
    monkeypatch.setattr(ap_scheduler, "scheduler", scheduler)
    monkeypatch.setattr(ap_scheduler.settings, "ERROR_LOG_RETENTION_DAYS", days)
    monkeypatch.setattr(ap_scheduler.settings, "SCHEDULER_ALLOW_CODE_EXEC", False)
    calls = []

    async def cleanup(days):
        calls.append(days)
        return {"days": days, "error_deleted": 2}

    monkeypatch.setattr(service, "cleanup_expired_error_logs", cleanup)
    ap_scheduler.SchedulerUtil._start_scheduler_local()
    try:
        ap_scheduler.SchedulerUtil._start_scheduler_local()  # 幂等注册
        job = scheduler.get_job(ap_scheduler.ERROR_LOG_CLEANUP_JOB_ID, jobstore="memory")
        assert not calls  # 启动时只安排计划，不立即删除历史数据。
        if days:
            assert len(scheduler.get_jobs()) == 1
            assert job.next_run_time.hour == 3 and job.next_run_time.minute == 15
            assert str(job.next_run_time.tzinfo) == "Asia/Shanghai"
            assert job.max_instances == 1 and job.coalesce
            assert JobService.get_scheduler_jobs()[0].schedulable is True
            assert ap_scheduler.SchedulerUtil.iter_unschedulable_jobs() == []
            assert await job.func() == {"days": days, "error_deleted": 2}
            assert calls == [days]
        else:
            assert job is None and not scheduler.get_jobs()
    finally:
        scheduler.shutdown()
        await asyncio.sleep(0)
