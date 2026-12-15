from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
from copy import deepcopy

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from testing_agent.core.config import Settings, load_settings
from testing_agent.core.http_diagnostics import LOGGER_NAME
from testing_agent.core.secrets import validate_runtime_secrets
from testing_agent.core.tracing import configure_tracing
from testing_agent.core.worker_protocol import WORKER_PROTOCOL_LOGGER
from testing_agent.services.super_admin import seed_super_admin


async def run_scheduler(settings: Settings) -> None:
    from testing_agent.services.scheduler import supervise
    from testing_agent.services.test_run_notifications import close_notification_clients

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, stop.set)
    try:
        await supervise(settings, stop)
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
        await close_notification_clients()


def main() -> None:
    parser = argparse.ArgumentParser(description="MTX Python control plane")
    parser.add_argument("--config", "-c", default="config/local.toml", help="config file path")
    parser.add_argument("--role", choices=("combined", "api", "scheduler"), default="combined")
    args = parser.parse_args()
    os.environ["APP_CONF"] = args.config
    settings = load_settings(args.config)
    validate_runtime_secrets(settings)
    if args.role == "scheduler":
        logging.basicConfig(level=logging.INFO)
        asyncio.run(run_scheduler(settings))
        return
    configure_tracing()
    asyncio.run(seed_super_admin(settings))
    log_config = deepcopy(LOGGING_CONFIG)
    for logger_name in (LOGGER_NAME, WORKER_PROTOCOL_LOGGER):
        log_config["loggers"][logger_name] = {
            "handlers": ["default"],
            "level": "INFO",
            "propagate": False,
        }
    uvicorn.run(
        "testing_agent.app:create_api_app"
        if args.role == "api"
        else "testing_agent.app:create_app",
        factory=True,
        host=settings.http_host,
        port=settings.http_port,
        reload=settings.env == "local",
        access_log=False,
        log_config=log_config,
    )


if __name__ == "__main__":
    main()
