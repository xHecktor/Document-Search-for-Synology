"""Apply memory limits to this PDF parser process only."""

import os

_job = None


def limit_memory(*, memory_bytes=1024**3, kill_children=False):
    global _job
    if os.name != "nt":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        return True
    from ..windows_job import WindowsJob

    try:
        job = WindowsJob.create(memory_bytes=memory_bytes, kill_on_close=kill_children)
    except OSError:
        return False
    try:
        job.assign_current_process()
    except OSError:
        job.close()
        return False
    _job = job
    return True
