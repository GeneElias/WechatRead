"""Single-host daily runner with a persistent success marker and process lock."""
import asyncio
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import uuid

from .cloud import private_write, run
from .store import TZ


async def scheduled_run(root, execute=run, clock=None):
    root = Path(root)
    clock = clock or (lambda: datetime.now(TZ))
    started = clock().astimezone(TZ)
    day = started.date().isoformat()
    state_dir = root / 'scheduler'
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state_dir / 'runner.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('已有服务器任务运行，本次检查跳过。', flush=True)
            return 0
        marker = state_dir / f'{day}.success.json'
        if marker.exists():
            # A corrupt marker must not silently suppress all future attempts.
            value = json.loads(marker.read_text())
            if value.get('date') != day or value.get('status') != 'executed':
                raise ValueError('Invalid daily success marker')
            print('北京时间当日任务已成功，本次检查跳过。', flush=True)
            return 0
        report_dir = root / 'reports' / day / uuid.uuid4().hex
        code = await execute(Path('config/actions.json'), root / 'cloud', report_dir)
        if code == 0:
            result = json.loads((report_dir / 'result.json').read_text())
            if result.get('mode') != 'daily' or result.get('status') != 'executed':
                raise ValueError('Daily execution not confirmed')
            finished = clock().astimezone(TZ)
            if finished.date() == started.date():
                private_write(marker, json.dumps({'date': day, 'status': 'executed',
                                                 'finished': finished.isoformat()}))
        return code


def main():
    os.umask(0o077)
    root = Path(os.environ.get('WEREAD_DATA_DIR', '/var/lib/weread'))
    try:
        return asyncio.run(scheduled_run(root))
    except Exception:
        print('服务器任务失败，请检查受保护的配置、状态目录和结果；本次未标记完成。', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
