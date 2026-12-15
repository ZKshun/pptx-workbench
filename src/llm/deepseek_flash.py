import base64
import json
import os
from io import BytesIO
from urllib.request import Request, urlopen

from PIL import Image


class DeepSeekFlash:
    name = "deepseek-flash"

    def __init__(self):
        self.key = os.environ["DEEPSEEK_API_KEY"]
        self.parameters = {
            "model": self.name,
            "temperature": 0.2,
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "max_tokens": 8192,
        }

    def __call__(self, prompt, data, previews):
        content = [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]
        for label, path in previews.items():
            if label.startswith("asset:"):
                with Image.open(path) as image:
                    image.thumbnail((512, 512))
                    buffer = BytesIO()
                    image.save(buffer, format="PNG")
                    raw = buffer.getvalue()
            else:
                raw = path.read_bytes()
            encoded = base64.b64encode(raw).decode("ascii")
            content.append({"type": "text", "text": label})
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
