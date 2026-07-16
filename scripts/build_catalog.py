#!/usr/bin/env python3
"""Scan brand_data/ and write data/catalog.json for the GitHub Pages site."""

from __future__ import annotations

import json
import re
from pathlib import Path

from pypinyin import Style, lazy_pinyin

ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = ROOT / "brand_data"
OUT_PATH = ROOT / "data" / "catalog.json"

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
PINNED_BRANDS = ("利群",)
SIZE_TAGS = (
    ("超细支", "超细支"),
    ("细支", "细支"),
    ("中支", "中支"),
    ("短支", "短支"),
    ("双中支", "中支"),
)


def parse_txt(path: Path) -> dict[str, str | list[str]]:
    fields: dict[str, str | list[str]] = {}
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "图片链接：":
            urls: list[str] = []
            i += 1
            while i < len(lines):
                item = lines[i].strip()
                if item.startswith("=") or not item:
                    break
                m = re.match(r"^\d+\.\s+(\S+)$", item)
                if m:
                    urls.append(m.group(1))
                elif item.startswith("http://") or item.startswith("https://"):
                    urls.append(item)
                else:
                    break
                i += 1
            fields["图片链接"] = urls
            continue
        if "：" in line:
            key, value = line.split("：", 1)
            fields[key.strip()] = value.strip()
        i += 1
    return fields


def parse_price(raw: str) -> float | None:
    if not raw:
        return None
    m = re.search(r"([\d.]+)", raw.replace(",", ""))
    return float(m.group(1)) if m else None


def size_tag(name: str, size: str) -> str:
    for needle, tag in SIZE_TAGS:
        if needle in name:
            return tag
    # Heuristic from mm length when name has no hint
    m = re.search(r"(\d+)\s*mm", size, re.I)
    if m:
        mm = int(m.group(1))
        if mm <= 75:
            return "短支"
        if mm >= 95:
            return "细支"
    return "常规"


def letter_for(name: str) -> str:
    py = lazy_pinyin(name, style=Style.FIRST_LETTER)
    if not py:
        return "#"
    ch = py[0][0].upper()
    return ch if "A" <= ch <= "Z" else "#"


def sort_images(files: list[Path]) -> list[str]:
    def key(p: Path):
        m = re.search(r"-(\d+)\.", p.name)
        return int(m.group(1)) if m else 10**9

    return [p.name for p in sorted(files, key=key)]


def build() -> dict:
    brands_out = []
    products_out = []

    brand_dirs = sorted(
        [d for d in BRAND_DIR.iterdir() if d.is_dir()],
        key=lambda d: lazy_pinyin(d.name),
    )

    for brand_dir in brand_dirs:
        brand_name = brand_dir.name
        brand_products = []

        for prod_dir in sorted(brand_dir.iterdir(), key=lambda d: lazy_pinyin(d.name)):
            if not prod_dir.is_dir():
                continue
            txts = list(prod_dir.glob("*.txt"))
            if not txts:
                continue
            fields = parse_txt(txts[0])
            name = fields.get("商品名称") or prod_dir.name
            ptype = fields.get("产品类型") or ""
            size = fields.get("规格尺寸") or ""
            price_raw = fields.get("条盒零售价") or ""
            price = parse_price(price_raw if isinstance(price_raw, str) else "")
            link_urls = fields.get("图片链接") or []
            if isinstance(link_urls, str):
                link_urls = [link_urls] if link_urls else []
            local_names = sort_images(
                [f for f in prod_dir.iterdir() if f.suffix.lower() in IMG_EXTS]
            )
            rel_base = f"brand_data/{brand_name}/{prod_dir.name}"
            local_paths = [f"{rel_base}/{img}" for img in local_names]

            # Detail gallery: prefer remote links (lightweight for GitHub Pages).
            # Product-list cover: prefer local photo so the secondary menu stays crisp/offline-friendly.
            if link_urls:
                images = list(link_urls)
            elif local_paths:
                images = list(local_paths)
            else:
                continue
            cover = local_paths[0] if local_paths else images[0]

            pid = f"{brand_name}/{prod_dir.name}"
            product = {
                "id": pid,
                "brand": brand_name,
                "name": name,
                "type": ptype,
                "size": size,
                "sizeTag": size_tag(name if isinstance(name, str) else "", size if isinstance(size, str) else ""),
                "price": price,
                "priceText": price_raw if isinstance(price_raw, str) else "",
                "boxBarcode": fields.get("小盒条码") or "",
                "cartonBarcode": fields.get("条盒条码") or "",
                "specs": fields.get("全部规格") or "",
                "cover": cover,
                "images": images,
            }
            products_out.append(product)
            brand_products.append(pid)

        if not brand_products:
            continue

        brands_out.append(
            {
                "name": brand_name,
                "letter": letter_for(brand_name),
                "count": len(brand_products),
                "products": brand_products,
            }
        )

    pinned = {name: None for name in PINNED_BRANDS}
    rest: list[dict] = []
    for b in brands_out:
        if b["name"] in pinned:
            pinned[b["name"]] = b
        else:
            rest.append(b)
    brands_sorted = [pinned[n] for n in PINNED_BRANDS if pinned[n]] + rest

    return {
        "generatedAt": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "brandCount": len(brands_sorted),
        "productCount": len(products_out),
        "brands": brands_sorted,
        "products": products_out,
    }


def main() -> None:
    if not BRAND_DIR.is_dir():
        raise SystemExit(f"Missing {BRAND_DIR}")
    catalog = build()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(catalog, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(
        f"Wrote {OUT_PATH.relative_to(ROOT)} "
        f"({catalog['brandCount']} brands, {catalog['productCount']} products)"
    )


if __name__ == "__main__":
    main()
