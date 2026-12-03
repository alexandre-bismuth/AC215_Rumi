"""my_step: one line on what this step does.

Reads:  e.g. normalized/items/arxiv/<day>.jsonl
Writes: e.g. derived/chunks/arxiv/<day>.jsonl, plus a run manifest
"""

import logging
import os
from datetime import date

from rumi_common import paths
from rumi_common.manifest import Run

log = logging.getLogger("my_step")


def run_day(day: date) -> None:
    run = Run("my_step", params={"day": day.isoformat()})
    # 1. Read the files below this step, and record each one:
    #      run.add_input(paths.items_file("arxiv", day))
    # 2. Do the work, setting run_id=run.run_id on every record you create.
    # 3. Write the outputs with write_jsonl, and record each one:
    #      run.add_output(paths.chunks_file("arxiv", day))
    log.info("processing %s in %s", day, paths.data_dir())
    log.info("wrote %s", run.save())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    run_day(date.fromisoformat(os.environ["RUMI_DAY"]))  # the day to process, from .env
