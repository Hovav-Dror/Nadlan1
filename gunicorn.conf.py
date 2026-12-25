"""Default config for the systemd launch from the application directory."""

import os
from pathlib import Path


def post_fork(server, worker):
    # The installed service pins the original national directory. Resolve the
    # local release link per worker so a HUP can also roll back cleanly.
    root = Path(__file__).resolve().parent
    active = root / "data_over_national_active"
    if (os.getenv("NADLAN2_DATA_DIR") == str(root / "data_over_national")
            and active.is_symlink() and (active / "manifest.json").is_file()):
        os.environ["NADLAN2_DATA_DIR"] = str(active.resolve())


threads = 2
timeout = 120


def _limit_threads(server):
    # The installed unit passes --threads 4, overriding plain config values.
    # Apply the same cap before forking on both startup and graceful reload.
    if server.cfg.threads > threads:
        server.cfg.set("threads", threads)


on_starting = _limit_threads
on_reload = _limit_threads


def post_worker_init(worker):
    pool = getattr(worker, "tpool", None)
    worker.log.info("Nadlan1 worker ready, HTTP thread limit %s, timeout %s",
                    getattr(pool, "_max_workers", worker.cfg.threads), worker.cfg.timeout)
