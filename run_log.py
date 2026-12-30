"""run_log.py — سطر JSON واحد لكل خطوة.

المعيار 8: يجب أن نستطيع إعادة بناء أي تشغيل من السجل وحده.
لذلك كل سطر يحمل run_id ورقم الخطوة ونوع الحدث وكل ما يلزم لفهمه.
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path


class RunLog:
    def __init__(self, log_dir: str | Path = "logs", run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.path = Path(log_dir) / f"{self.run_id}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.step = 0

    def write(self, event: str, **fields) -> dict:
        self.step += 1
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "step": self.step,
            "event": event,
            **fields,
        }
        # نكتب فورًا ولا ننتظر نهاية التشغيل، حتى لا نفقد السجل إن انهار البرنامج
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        return record

    def read_all(self) -> list[dict]:
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(line) for line in f]
