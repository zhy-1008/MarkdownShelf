"""由 Qt 主线程管理的后台任务和进度协议。"""

from .dispatcher import JobDispatcher, QueueFull
from .protocol import JobContext, JobError, JobState, JobTicket, JobUpdate, Phase, Progress

__all__ = [
    "JobContext", "JobDispatcher", "JobError", "JobState", "JobTicket", "JobUpdate",
    "Phase", "Progress", "QueueFull",
]
