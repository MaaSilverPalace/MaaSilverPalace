"""Collect Silver Palace character heads or crop an existing collection offline.

The site's game assets are credited to HappyElements. Keep the original WebP
collection local. Only the cropped PNG templates are used by the application.
"""

import argparse
import json
import re
import tempfile
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image

ORIGIN = "https://sp.csxylic.com"
INDEX = "/characters/"
CHARACTER = re.compile(r"/characters/([0-9]+)/")
HEAD = re.compile(r"/icons/Character/CharacterHead/([A-Za-z0-9_-]+\.webp)")


class WikiPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.characters = set()
        self.skins = set()
        self.heads = {}
        self.skin_names = []
        self._skin_name = None

    def handle_data(self, data):
        if self._skin_name is not None:
            self._skin_name.append(data)

    def handle_endtag(self, tag):
        if tag == "h3" and self._skin_name is not None:
            self.skin_names.append("".join(self._skin_name).strip())
            self._skin_name = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "a" and (link := CHARACTER.fullmatch(attrs.get("href") or "")):
            self.characters.add(link[1])
        classes = (attrs.get("class") or "").split()
        if tag == "h3" and "skin-dossier__name" in classes:
            self._skin_name = []
        skin_id = attrs.get("data-skin-id") or ""
        if tag == "button" and "char-skin-pill" in classes and skin_id.isascii() and skin_id.isdigit():
            self.skins.add(skin_id)
        if tag != "img" or attrs.get("data-type") != "head" or "char-view-img" not in classes:
            return
        path = attrs.get("data-lightbox-original") or attrs.get("data-src") or ""
        alt = (attrs.get("alt") or "").split(" · ")
        if not (skin_id.isascii() and skin_id.isdigit() and HEAD.fullmatch(path)
                and len(alt) in (2, 3) and all(alt) and alt[-1] == "头像"):
            raise ValueError(f"Wiki 的皮肤 {skin_id} 头像条目格式已变化：{alt!r}")
        record = (alt[0], alt[1] if len(alt) == 3 else "", path)
        if self.heads.setdefault(skin_id, record) != record:
            raise ValueError(f"Wiki 的皮肤 {skin_id} 对应多个头像")


def fetch(path, *, limit):
    url = ORIGIN + path
    req = Request(url, headers={"User-Agent": "local-avatar-research/1.0"})
    with urlopen(req, timeout=30) as response:
        if response.geturl() != url:
            raise ValueError(f"Wiki 资源地址发生重定向：{path}")
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError(f"Wiki 资源超出大小限制：{path}")
    return content


def parse(html):
    page = WikiPage()
    page.feed(html)
    page.close()
    return page


def write_index(dest, rows):
    lines = ["# 白银之城 Wiki 角色头像", "", f"来源：[银城档案室]({ORIGIN}{INDEX})。游戏图像 © HappyElements / 乐元素。",
             "原始 WebP 仅保存在本地，MSA 使用裁剪后的 PNG 模板。", "", "| 角色 | 皮肤 | 头像 | 来源 |", "| --- | --- | --- | --- |"]
    for row in rows:
        character = row["character"].replace("|", "\\|")
        skin = row["skin"].replace("|", "\\|")
        lines.append(f"| {character} | {skin} | [WebP]({row['file']}) | [详情]({row['page']}) |")
    (dest / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def collect(dest):
    if dest.exists():
        raise FileExistsError(f"输出目录已存在，不覆盖：{dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    index = parse(fetch(INDEX, limit=2_000_000).decode("utf-8"))
    if not index.characters:
        raise ValueError("没有在 Wiki 索引中找到角色")
    rows = []
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="avatars-download-") as temp:
        stage = Path(temp) / "collection"
        stage.mkdir()
        (stage / "heads").mkdir()
        for character_id in sorted(index.characters, key=int):
            page = f"{INDEX}{character_id}/"
            detail = parse(fetch(page, limit=4_000_000).decode("utf-8"))
            expected = detail.skins or detail.heads.keys()
            if not detail.heads or expected - detail.heads.keys() or len(detail.skin_names) != len(detail.heads):
                raise ValueError(f"角色 {character_id} 的皮肤清单与头像数量不一致")
            for skin_id, (character, skin, path) in sorted(detail.heads.items()):
                if not skin and len(detail.skin_names) == 1:
                    skin = detail.skin_names[0]
                if skin not in detail.skin_names:
                    raise ValueError(f"角色 {character_id} 的皮肤 {skin_id} 无法与名称对应")
                data = fetch(path, limit=1_000_000)
                with Image.open(BytesIO(data), formats=["WEBP"]) as image:
                    if image.size != (256, 256):
                        raise ValueError(f"头像尺寸不符合预期：{path} ({image.size})")
                    image.load()
                file = f"heads/{character_id}-{skin_id}.webp"
                (stage / file).write_bytes(data)
                rows.append({"character_id": character_id, "character": character, "skin_id": skin_id,
                             "skin": skin, "file": file, "image": ORIGIN + path, "page": ORIGIN + page})
        (stage / "manifest.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        write_index(stage, rows)
        stage.rename(dest)
    return len(index.characters), len(rows)


def make_templates(collection, dest):
    """Crop each head once, excluding the card borders, badges and level."""
    collection = collection.resolve()
    dest = dest.resolve()
    rows = json.loads((collection / "manifest.json").read_text(encoding="utf-8"))
    targets = set()
    for row in rows:
        source = (collection / row["file"]).resolve()
        folder = f"{row['character_id']}-{row['character']}"
        target = (dest / folder / f"{row['skin']}.png").resolve()
        if not source.is_relative_to(collection) or not target.is_relative_to(dest):
            raise ValueError(f"头像路径超出目录：{row['file']}")
        if target in targets:
            raise ValueError(f"头像模板重名：{target}")
        targets.add(target)
        with Image.open(source) as image:
            if image.size != (256, 256):
                raise ValueError(f"头像尺寸不符合预期：{source} ({image.size})")
            face = image.convert("RGB").crop((54, 54, 202, 202))
            target.parent.mkdir(parents=True, exist_ok=True)
            face.resize((58, 58), Image.Resampling.LANCZOS).save(target)
    return len(targets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection", type=Path, help="local WebP directory, e.g. .local/gift-wiki-avatars")
    parser.add_argument("--templates", type=Path, metavar="DEST",
                        help="crop an existing collection offline, e.g. --templates assets/templates/gift")
    args = parser.parse_args()
    if args.templates is not None:
        count = make_templates(args.collection, args.templates)
        print(f"{count} templates: {args.templates}")
    else:
        characters, images = collect(args.collection)
        print(f"{characters} characters, {images} avatars: {args.collection}")


if __name__ == "__main__":
    main()
