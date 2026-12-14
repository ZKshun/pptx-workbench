import base64
import json
import os
from urllib.request import Request, urlopen


class DeepSeek:
    def __init__(self):
        self.key = os.environ["DEEPSEEK_API_KEY"]
        self.parameters = {
            "model": os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
            "temperature": 0.2,
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "max_tokens": 8192,
        }

    def __call__(self, prompt, data, previews):
        content = [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]
        for sample_id, path in previews.items():
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            content.append({"type": "text", "text": sample_id})
            content.append({"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + encoded, "detail": "low"}})
        messages = [{"role": "system", "content": prompt.read_text("utf-8")},
                    {"role": "user", "content": content}]
        request = Request("https://api.deepseek.com/chat/completions",
                          data=json.dumps({**self.parameters, "messages": messages}).encode(),
                          headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        with urlopen(request, timeout=180) as response:
            choice = json.load(response)["choices"][0]
        if choice["finish_reason"] != "stop":
            raise ValueError(f"模型未完成输出 {choice['finish_reason']}")
        return json.loads(choice["message"]["content"])
