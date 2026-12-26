"""Optional smoke test of a configured local HTTP streaming chat deployment."""
import json
import os
from urllib.request import Request, urlopen

if __name__ == "__main__":
    if os.getenv("ALLOW_LIVE_MODEL") != "1":
        raise SystemExit("需要显式允许模型费用")
    port = int(os.getenv("CHAT_PORT", "8000"))
    message = {"message": "不用任何工具，请用一句话解释什么是队列。", "character_id": "sweet"}
    request = Request(f"http://127.0.0.1:{port}/api/v1/gf/stream", data=json.dumps(message).encode(),
                      headers={"Content-Type": "application/json"})
    pieces = 0
    done = False
    with urlopen(request, timeout=120) as response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            event = json.loads(line[5:])
            if event.get("type") == "error":
                raise SystemExit("流式接口报错，请检查测试服务")
            if event.get("type") == "token" and event.get("content", "").strip():
                pieces += 1
            if event.get("type") == "done":
                done = True
                break
    if not done or not pieces:
        raise SystemExit("未获得完整回复")
    print("聊天成功，非空文本分片数", pieces)
