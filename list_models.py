"""list_models.py — يسأل المزوّد: ما النماذج المتاحة لمفتاحي الآن؟

    python list_models.py

بدل أن نخمّن اسم النموذج (أسماء النماذج تتغير كثيرًا)، نسأل الـ API نفسه.
"""

from llm import make_client

client, _ = make_client(require_model=False)
names = sorted(m.id for m in client.models.list())
for name in names:
    print(name)
print(f"\n{len(names)} models. Put one in .env as MODEL_NAME=<name>")
