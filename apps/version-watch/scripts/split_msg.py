#!/usr/bin/env python3
"""split_msg.py <файл> <каталог>: делит длинный текст на части по границам абзацев (до 3500 символов; лимит Telegram 4096)
и пишет их в каталог как part-01.txt, part-02.txt…; абзац длиннее лимита режется по строкам."""
import os
import sys

LIMIT = 3500
text = open(sys.argv[1], encoding="utf-8").read().strip()
parts, cur = [], ""
for para in text.split("\n\n"):
    while len(para) > LIMIT:                      # одиночный гигантский абзац: режем по границе строки
        cut = para.rfind("\n", 0, LIMIT)
        cut = cut if cut > 0 else LIMIT
        if cur:
            parts.append(cur); cur = ""
        parts.append(para[:cut]); para = para[cut:].lstrip("\n")
    if cur and len(cur) + 2 + len(para) > LIMIT:
        parts.append(cur); cur = para
    else:
        cur = (cur + "\n\n" + para) if cur else para
if cur:
    parts.append(cur)
os.makedirs(sys.argv[2], exist_ok=True)
for i, p in enumerate(parts, 1):
    open(os.path.join(sys.argv[2], f"part-{i:02d}.txt"), "w", encoding="utf-8").write(p + "\n")
print(len(parts))
