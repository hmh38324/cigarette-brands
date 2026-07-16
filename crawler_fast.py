import argparse
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "http://www.etmoc.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}
REQUEST_DELAY = 1.0
IMAGE_DOWNLOAD_WORKERS = 6
IMAGE_DOWNLOAD_RETRIES = 2
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brand_data")


def safe_filename(s):
    s = s.strip()
    for ch in r'\/:*?"<>|':
        s = s.replace(ch, "")
    return s


def str_to_hex(s):
    return "".join(hex(ord(c))[2:] for c in s)


def _req(url, session, delay):
    if delay > 0:
        time.sleep(delay)
    resp = session.get(url, timeout=30)
    resp.encoding = "utf-8"
    if len(resp.text) < 3000 and "security_verify" in resp.text:
        w, h = 1536, 864
        vd = str_to_hex(f"{w},{h}")
        sc = str_to_hex(url)
        session.cookies.set("srcurl", sc, domain="www.etmoc.com", path="/")
        sep = "&" if "?" in url else "?"
        time.sleep(0.5)
        session.get(f"{url}{sep}security_verify_data={vd}", timeout=30)
        time.sleep(0.5)
        resp = session.get(url, timeout=30)
        resp.encoding = "utf-8"
    return resp


def get_brands(session, delay, retries=3):
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            url = f"{BASE_URL}/Firms/BrandAll"
            soup = BeautifulSoup(_req(url, session, delay).text, "html.parser")
            brands = []
            for h4 in soup.find_all("h4"):
                t = h4.get_text(strip=True)
                if t.startswith("大陆品牌"):
                    ul = h4.find_next("ul")
                    if ul is None:
                        break
                    for a in ul.find_all("a", href=re.compile(r"BrandShow\?Id=")):
                        m = re.search(r"Id=(\d+)", a["href"])
                        if m:
                            brands.append({"id": m.group(1), "name": a.get_text().strip()})
                    break
            seen = set()
            deduped = []
            for b in brands:
                if b["id"] not in seen:
                    seen.add(b["id"])
                    deduped.append(b)
            if deduped:
                return deduped
            last_err = "品牌列表为空"
            print(f"  [WARN] 第 {attempt}/{retries} 次获取品牌列表为空，重试…")
        except Exception as e:
            last_err = e
            print(f"  [WARN] 第 {attempt}/{retries} 次获取品牌失败：{e}")
        time.sleep(1.5 * attempt)
    raise RuntimeError(f"无法获取品牌列表：{last_err}")


def get_brand_products(brand_id, session, delay):
    products = []
    page = 1
    while True:
        url = f"{BASE_URL}/Firms/BrandShow?Id={brand_id}&page={page}"
        soup = BeautifulSoup(_req(url, session, delay).text, "html.parser")
        for h4 in soup.find_all("h4"):
            if "产品系列" in h4.get_text():
                ul = h4.find_next("ul")
                if ul is None:
                    break
                for li in ul.find_all("li", recursive=False):
                    link = li.find("a", href=re.compile(r"Product\?Id="))
                    if link is None:
                        continue
                    m = re.search(r"Id=(\d+)", link["href"])
                    if not m:
                        continue
                    pid = m.group(1)
                    name_a = li.select_one(".li-p-t a")
                    pname = name_a.get_text().strip() if name_a else ""
                    img = li.find("img")
                    img_url = urljoin(BASE_URL, img["src"]) if img and img.get("src") else ""
                    specs_lines = []
                    for cls in (".li-p-t p", ".li-p-b p", ".li-p-p p"):
                        for p in li.select(cls):
                            specs_lines.append(p.get_text(strip=True))
                    products.append({
                        "id": pid, "name": pname,
                        "img_url": img_url, "specs": specs_lines,
                    })
                break
        if not soup.find("a", string="下一页"):
            break
        page += 1
    return products


def get_product_images(product_id, session, delay):
    url = f"{BASE_URL}/Firms/ProdPicShow?Id={product_id}"
    soup = BeautifulSoup(_req(url, session, delay).text, "html.parser")
    urls = []
    for elem in soup.find_all(attrs={"data-img": True}):
        path = elem.get("data-img", "")
        if path:
            fu = urljoin(BASE_URL, path)
            if fu not in urls:
                urls.append(fu)
    return urls


_thread_local = threading.local()


def _image_session():
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update(HEADERS)
        _thread_local.session = session
    return session


def download_image(url, filepath):
    if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
        return True
    session = _image_session()
    for attempt in range(IMAGE_DOWNLOAD_RETRIES + 1):
        try:
            with session.get(url, timeout=30, stream=True) as resp:
                resp.raise_for_status()
                with open(filepath, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=64 * 1024):
                        if chunk:
                            f.write(chunk)
            return True
        except Exception:
            if attempt < IMAGE_DOWNLOAD_RETRIES:
                time.sleep(0.3 * (attempt + 1))
            else:
                return False


def download_images_batch(tasks, workers):
    if not tasks:
        return 0
    ok_count = 0
    worker_count = min(workers, len(tasks))
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futs = [
            executor.submit(download_image, url, path)
            for url, path in tasks
        ]
        for fut in as_completed(futs):
            if fut.result():
                ok_count += 1
    return ok_count


def parse_product_specs(prod):
    info = {"id": prod["id"], "name": prod["name"]}
    for line in prod["specs"]:
        bc = re.search(r"\d{13}", line)
        if bc:
            if "小盒" in line:
                info["barcode_box"] = bc.group()
            elif "条盒" in line:
                info["barcode_carton"] = bc.group()
        pm = re.search(r"[\d.]+(?=元/(?:条|盒))", line)
        if pm:
            v = pm.group()
            val = float(v) if "." in v else int(v)
            if "条" in line:
                info["price_carton"] = val
            elif "盒" in line:
                info["price_box"] = val
        if "元/" in line or "条码" in line or "盒码" in line:
            continue
        if line and ("mm" in line or "支" in line or "细" in line or "中" in line):
            txt = " ".join(line.replace("\xa0", "").split())
            info["spec_text"] = txt
            for tk in ["烤烟型", "混合型", "雪茄型", "外香型", "晒烟型", "晾晒烟"]:
                if tk in line:
                    info["product_type"] = tk
                    break
            sm = re.search(r"\d+mm", line)
            if sm:
                info["spec_size"] = sm.group(0)
    return info


def collect_img_urls(prod, session, delay):
    try:
        img_urls = get_product_images(prod["id"], session, delay)
    except Exception:
        img_urls = []

    if not img_urls and prod["img_url"]:
        img_urls = [prod["img_url"]]
    elif img_urls and prod["img_url"] and prod["img_url"] not in img_urls:
        img_urls.insert(0, prod["img_url"])
    return img_urls


def format_product_txt(info):
    lines = []
    lines.append("=" * 50)
    lines.append("商品名称：" + info.get("name", ""))
    if info.get("id"):
        lines.append("产品ID：" + str(info["id"]))
    lines.append("产品类型：" + info.get("product_type", ""))
    lines.append("规格尺寸：" + info.get("spec_size", ""))
    if info.get("barcode_box"):
        lines.append("小盒条码：" + info["barcode_box"])
    if info.get("barcode_carton"):
        lines.append("条盒条码：" + info["barcode_carton"])
    if info.get("price_box"):
        lines.append("小盒零售价：" + str(info["price_box"]) + "元/盒")
    if info.get("price_carton"):
        lines.append("条盒零售价：" + str(info["price_carton"]) + "元/条")
    if info.get("spec_text"):
        lines.append("全部规格：" + info["spec_text"])
    img_urls = info.get("img_urls") or []
    lines.append("图片数量：" + str(len(img_urls) or info.get("image_count", 0)))
    if img_urls:
        lines.append("图片链接：")
        for i, url in enumerate(img_urls, 1):
            lines.append(f"{i}. {url}")
    lines.append("=" * 50)
    return "\n".join(lines)


def parse_args():
    parser = argparse.ArgumentParser(
        description="香烟品牌爬虫：可下载图片，或只采集图片链接供 GitHub Pages 外链使用"
    )
    parser.add_argument(
        "--mode",
        choices=("links", "download", "both"),
        default="links",
        help="links=只写图片链接（默认）；download=只下载图片；both=链接+下载",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=IMAGE_DOWNLOAD_WORKERS,
        help=f"图片下载并发数（默认 {IMAGE_DOWNLOAD_WORKERS}）",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        help="页面请求间隔秒数（links 默认 0.35，其它默认 1.0）",
    )
    parser.add_argument(
        "--brand",
        action="append",
        default=[],
        help="只处理指定品牌名，可重复传入",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="若产品 txt 已含图片链接则跳过（便于断点续跑）",
    )
    return parser.parse_args()


def txt_has_image_links(txt_path):
    if not os.path.isfile(txt_path):
        return False
    try:
        with open(txt_path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except OSError:
        return False
    return "图片链接：" in text and "http://" in text


def main():
    args = parse_args()
    workers = max(1, args.workers)
    mode = args.mode
    save_links = mode in ("links", "both")
    do_download = mode in ("download", "both")
    delay = args.delay if args.delay is not None else (0.35 if mode == "links" else REQUEST_DELAY)
    brand_filter = set(args.brand) if args.brand else None
    skip_existing = args.skip_existing

    start_time = time.time()
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print("输出目录：" + OUTPUT_DIR)
    print(f"模式：{mode} | 请求间隔：{delay}s" + (f" | 下载并发：{workers}" if do_download else ""))
    if skip_existing:
        print("已启用 --skip-existing（跳过已有图片链接的产品）")
    print("=" * 60)

    session = requests.Session()
    session.headers.update(HEADERS)
    brands = get_brands(session, delay)
    if brand_filter:
        brands = [b for b in brands if b["name"] in brand_filter]
        missing = brand_filter - {b["name"] for b in brands}
        if missing:
            print("未匹配到的品牌：" + ", ".join(sorted(missing)))
    total_brands = len(brands)
    total_products = 0
    total_images = 0
    total_urls = 0

    for idx, brand in enumerate(brands, 1):
        brand_name = brand["name"]
        brand_dir = os.path.join(OUTPUT_DIR, safe_filename(brand_name))
        print(f"\n[{idx}/{total_brands}] 正在处理：" + brand_name + " (ID=" + brand["id"] + ")")
        print("-" * 40)
        sys.stdout.flush()

        products = get_brand_products(brand["id"], session, delay)
        if not products:
            print("  [SKIP] 没有产品")
            continue

        for prod in products:
            pname = prod["name"]
            pname_safe = safe_filename(pname)
            prod_dir = os.path.join(brand_dir, pname_safe)
            txt_path = os.path.join(prod_dir, f"{pname_safe}.txt")
            if skip_existing and txt_has_image_links(txt_path):
                print(f"  [SKIP] {pname} | 已有链接")
                total_products += 1
                sys.stdout.flush()
                continue

            info = parse_product_specs(prod)
            img_urls = collect_img_urls(prod, session, delay)
            info["img_urls"] = img_urls
            info["image_count"] = len(img_urls)
            total_urls += len(img_urls)

            os.makedirs(prod_dir, exist_ok=True)

            if do_download:
                download_tasks = []
                for i, img_url in enumerate(img_urls, 1):
                    filename = f"{safe_filename(brand_name)}-{pname_safe}-{i}.jpg"
                    filepath = os.path.join(prod_dir, filename)
                    download_tasks.append((img_url, filepath))
                total_images += download_images_batch(download_tasks, workers)

            if save_links or not do_download:
                txt_content = format_product_txt(info)
            else:
                # download-only: keep legacy txt without URL list
                info_no_urls = dict(info)
                info_no_urls.pop("img_urls", None)
                txt_content = format_product_txt(info_no_urls)

            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(txt_content)

            total_products += 1
            print(f"  [OK] {pname} | {len(img_urls)} urls")
            sys.stdout.flush()

    session.close()
    elapsed = time.time() - start_time
    print("\n" + "=" * 60)
    print(
        f"完成！{total_brands} 品牌，{total_products} 产品，"
        f"{total_urls} 链接" + (f"，{total_images} 图片" if do_download else "")
    )
    print(f"耗时：{elapsed:.1f} 秒")
    print(f"输出：{OUTPUT_DIR}")


if __name__ == "__main__":
    main()
