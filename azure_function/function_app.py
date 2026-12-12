import azure.functions as func
import logging
import os
import sys

# allow importing src package bundled in deployment
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from src.main import run

app = func.FunctionApp()

@app.timer_trigger(schedule="0 0 6 * * *", arg_name="timer", run_on_startup=False)
def secret_expiry_timer(timer: func.TimerRequest) -> None:
    logging.info("Secret expiry alert run started")
    try:
        run(config_path=os.path.join(os.path.dirname(__file__), "..", "config.yaml"), dry_run=False)
    except Exception as e:
        logging.exception("Run failed: %s", e)
        raise