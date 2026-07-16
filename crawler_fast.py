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


def _req(url, session):
    time.sleep(REQUEST_DELAY)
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


def get_brands(session):
    url = f"{BASE_URL}/Firms/BrandAll"
    soup = BeautifulSoup(_req(url, session).text, "html.parser")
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
    return deduped


def get_brand_products(brand_id, session):
    products = []
    page = 1
    while True:
        url = f"{BASE_URL}/Firms/BrandShow?Id={brand_id}&page={page}"
        soup = BeautifulSoup(_req(url, session).text, "html.parser")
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


def get_product_images(product_id, session):
    url = f"{BASE_URL}/Firms/ProdPicShow?Id={product_id}"
    soup = BeautifulSoup(_req(url, session).text, "html.parser")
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


def format_product_txt(info):
    lines = []
    lines.append("=" * 50)
    lines.append("商品名称：" + info.get("name", ""))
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
    lines.append("图片数量：" + str(info.get("image_count", 0)))
    lines.append("=" * 50)
    return "\n".join(lines)


def parse_args():
    parser = argparse.ArgumentParser(description="香烟品牌爬虫（图片并发下载版）")
    parser.add_argument(
        "--workers",
        type=int,
        default=IMAGE_DOWNLOAD_WORKERS,
        help=f"图片下载并发数（默认 {IMAGE_DOWNLOAD_WORKERS}）",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    workers = max(1, args.workers)

    start_time = time.time()
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print("输出目录：" + OUTPUT_DIR)
    print(f"图片并发数：{workers}")
    print("=" * 60)

    session = requests.Session()
    session.headers.update(HEADERS)
    brands = get_brands(session)
    total_brands = len(brands)
    total_products = 0
    total_images = 0

    for idx, brand in enumerate(brands, 1):
        brand_name = brand["name"]
        brand_dir = os.path.join(OUTPUT_DIR, safe_filename(brand_name))
        print(f"\n[{idx}/{total_brands}] 正在处理：" + brand_name + " (ID=" + brand["id"] + ")")
        print("-" * 40)
        sys.stdout.flush()

        products = get_brand_products(brand["id"], session)
        if not products:
            print("  [SKIP] 没有产品")
            continue

        for prod in products:
            pname = prod["name"]
            pname_safe = safe_filename(pname)

            info = {"id": prod["id"], "name": pname}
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

            try:
                img_urls = get_product_images(prod["id"], session)
            except Exception:
                img_urls = []

            if not img_urls and prod["img_url"]:
                img_urls = [prod["img_url"]]
            elif img_urls and prod["img_url"] and prod["img_url"] not in img_urls:
                img_urls.insert(0, prod["img_url"])

            info["image_count"] = len(img_urls)

            prod_dir = os.path.join(brand_dir, pname_safe)
            os.makedirs(prod_dir, exist_ok=True)

            download_tasks = []
            for i, img_url in enumerate(img_urls, 1):
                filename = f"{safe_filename(brand_name)}-{pname_safe}-{i}.jpg"
                filepath = os.path.join(prod_dir, filename)
                download_tasks.append((img_url, filepath))
            total_images += download_images_batch(download_tasks, workers)

            txt_content = format_product_txt(info)
            txt_path = os.path.join(prod_dir, f"{pname_safe}.txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(txt_content)

            total_products += 1
            print(f"  [OK] {pname} | {len(img_urls)} images")
            sys.stdout.flush()

    session.close()
    elapsed = time.time() - start_time
    print("\n" + "=" * 60)
    print(f"完成！{total_brands} 品牌，{total_products} 产品，{total_images} 图片")
    print(f"耗时：{elapsed:.1f} 秒")
    print(f"输出：{OUTPUT_DIR}")


if __name__ == "__main__":
    main()
