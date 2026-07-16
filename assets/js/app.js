const STATE = {
  catalog: null,
  byId: new Map(),
  brandsByName: new Map(),
  letterFilter: "全部",
  typeFilter: "全部",
  sizeFilter: "全部",
  brand: null,
  productId: null,
};

const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");

const els = {
  workspace: document.querySelector(".workspace"),
  columns: document.getElementById("columns"),
  brandList: document.getElementById("brand-list"),
  letterBar: document.getElementById("letter-bar"),
  productList: document.getElementById("product-list"),
  detailPane: document.getElementById("detail-pane"),
  viewerTitle: document.getElementById("viewer-title"),
  viewerMeta: document.getElementById("viewer-meta"),
  brandCount: document.getElementById("brand-count"),
  productCount: document.getElementById("product-count"),
  productColTitle: document.getElementById("product-col-title"),
  statsMeta: document.getElementById("stats-meta"),
  toolbar: document.getElementById("toolbar"),
  filterType: document.getElementById("filter-type"),
  filterSize: document.getElementById("filter-size"),
};

function encodePath(path) {
  return path
    .split("/")
    .map((seg) => encodeURIComponent(seg))
    .join("/");
}

/** Absolute http(s) URLs pass through; relative paths are encoded for GitHub Pages. */
function resolveImageSrc(src) {
  if (!src) return src;
  if (/^https?:\/\//i.test(src)) {
    // GitHub Pages is HTTPS; etmoc only serves HTTP. Proxy upgrades mixed content.
    if (location.protocol === "https:" && /^http:\/\//i.test(src)) {
      const bare = src.replace(/^http:\/\//i, "");
      return `https://images.weserv.nl/?url=${encodeURIComponent(bare)}&output=webp`;
    }
    return src;
  }
  return encodePath(src);
}

function lazyImg(src, alt = "") {
  const img = document.createElement("img");
  img.alt = alt;
  img.loading = "lazy";
  img.decoding = "async";
  img.referrerPolicy = "no-referrer";
  img.addEventListener("load", () => img.classList.add("is-loaded"), { once: true });
  img.addEventListener(
    "error",
    () => {
      img.classList.add("is-loaded");
      img.style.opacity = "0.25";
    },
    { once: true }
  );
  img.src = resolveImageSrc(src);
  return img;
}

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "className") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k === "dataset") Object.assign(node.dataset, v);
    else if (k.startsWith("on") && typeof v === "function") {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else if (v !== undefined && v !== null) {
      node.setAttribute(k, v);
    }
  }
  for (const child of [].concat(children)) {
    if (child == null || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

function parseRoute() {
  const raw = (location.hash.replace(/^#\/?/, "") || "").trim();
  if (!raw) return { name: "home" };
  const parts = raw.split("/").map(decodeURIComponent);
  if (parts[0] === "brand" && parts[1]) {
    return { name: "brand", brand: parts.slice(1).join("/") };
  }
  if (parts[0] === "product" && parts[1]) {
    return { name: "product", id: parts.slice(1).join("/") };
  }
  return { name: "home" };
}

function syncHash() {
  let next = "#/";
  if (STATE.productId) {
    next = `#/product/${encodeURIComponent(STATE.productId)}`;
  } else if (STATE.brand) {
    next = `#/brand/${encodeURIComponent(STATE.brand)}`;
  }
  if (location.hash !== next) location.hash = next;
}

function matchProduct(p) {
  if (STATE.typeFilter !== "全部" && p.type !== STATE.typeFilter) return false;
  if (STATE.sizeFilter !== "全部" && p.sizeTag !== STATE.sizeFilter) return false;
  return true;
}

function matchBrand(b) {
  if (STATE.letterFilter !== "全部" && b.letter !== STATE.letterFilter) return false;
  return true;
}

function uniqueTypes(products) {
  const set = new Set();
  for (const p of products) if (p.type) set.add(p.type);
  return ["全部", ...[...set].sort()];
}

function uniqueSizeTags(products) {
  const order = ["全部", "常规", "中支", "细支", "超细支", "短支"];
  const set = new Set(products.map((p) => p.sizeTag).filter(Boolean));
  return order.filter((x) => x === "全部" || set.has(x));
}

function setMobileLevel() {
  let level = "brands";
  if (STATE.productId) level = "detail";
  else if (STATE.brand) level = "products";
  els.workspace.dataset.level = level;
}

function chipGroup(container, label, items, active, onPick) {
  container.dataset.label = label;
  container.replaceChildren(
    ...items.map((item) =>
      el(
        "button",
        {
          type: "button",
          className: `chip${item === active ? " is-active" : ""}`,
          onClick: () => onPick(item),
        },
        item
      )
    )
  );
}

function updateToolbar(scopeProducts) {
  const show = Boolean(STATE.brand);
  els.toolbar.hidden = !show;
  if (!show) return;

  const products = scopeProducts;
  chipGroup(els.filterType, "类型", uniqueTypes(products), STATE.typeFilter, (v) => {
    STATE.typeFilter = v;
    renderAll({ skipHash: true });
  });
  chipGroup(els.filterSize, "规格", uniqueSizeTags(products), STATE.sizeFilter, (v) => {
    STATE.sizeFilter = v;
    renderAll({ skipHash: true });
  });
}

function renderLetterBar() {
  if (!STATE.catalog) {
    els.letterBar.hidden = true;
    return;
  }

  const available = new Set();
  for (const b of STATE.catalog.brands) {
    if (b.letter && LETTERS.includes(b.letter)) available.add(b.letter);
  }

  const letters = LETTERS.filter((L) => available.has(L));
  if (!letters.length) {
    els.letterBar.replaceChildren();
    els.letterBar.hidden = true;
    return;
  }

  if (STATE.letterFilter !== "全部" && !available.has(STATE.letterFilter)) {
    STATE.letterFilter = "全部";
  }

  els.letterBar.hidden = false;
  els.letterBar.replaceChildren(
    el(
      "button",
      {
        type: "button",
        className: `letter-btn${STATE.letterFilter === "全部" ? " is-active" : ""}`,
        dataset: { letter: "全部" },
      },
      "全部"
    ),
    ...letters.map((L) =>
      el(
        "button",
        {
          type: "button",
          className: `letter-btn${STATE.letterFilter === L ? " is-active" : ""}`,
          dataset: { letter: L },
        },
        L
      )
    )
  );
}

const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");
const PINNED_BRANDS = ["利群"];

function isPinnedBrand(name) {
  return PINNED_BRANDS.includes(name);
}

function brandRow(b) {
  return el(
    "button",
    {
      type: "button",
      className: `row${STATE.brand === b.name ? " is-selected" : ""}${isPinnedBrand(b.name) ? " is-pinned" : ""}`,
      onClick: () => {
        STATE.brand = b.name;
        STATE.productId = null;
        STATE.typeFilter = "全部";
        STATE.sizeFilter = "全部";
        renderAll();
      },
    },
    [
      el("span", { className: "row-main row-inline" }, [
        el("span", { className: "row-title", text: b.name }),
        el("span", { className: "row-num", text: String(b.count) }),
      ]),
      el("span", { className: "row-chevron", text: "›" }),
    ]
  );
}

function renderBrandColumn() {
  renderLetterBar();

  const brands = STATE.catalog.brands.filter(matchBrand);
  els.brandCount.textContent = `${brands.length}`;

  if (!brands.length) {
    els.brandList.replaceChildren(el("p", { className: "col-placeholder", text: "无匹配品牌" }));
    return;
  }

  const pinned = [];
  const rest = [];
  const pinnedSet = new Set(PINNED_BRANDS);
  // Keep PINNED_BRANDS order, then remaining brands
  for (const name of PINNED_BRANDS) {
    const hit = brands.find((b) => b.name === name);
    if (hit) pinned.push(hit);
  }
  for (const b of brands) {
    if (!pinnedSet.has(b.name)) rest.push(b);
  }

  const byLetter = new Map();
  for (const b of rest) {
    const letter = b.letter && LETTERS.includes(b.letter) ? b.letter : "#";
    if (!byLetter.has(letter)) byLetter.set(letter, []);
    byLetter.get(letter).push(b);
  }

  const letters = [...byLetter.keys()].sort((a, b) => {
    if (a === "#") return 1;
    if (b === "#") return -1;
    return a.localeCompare(b);
  });

  const frag = document.createDocumentFragment();
  const showAll = STATE.letterFilter === "全部";

  if (pinned.length) {
    if (showAll) {
      frag.append(el("div", { className: "letter-sticky is-pinned", text: "置顶" }));
      for (const b of pinned) frag.append(brandRow(b));
    } else {
      // Letter filter active: keep pinned brand first within its letter group
      for (const b of pinned) {
        const letter = b.letter && LETTERS.includes(b.letter) ? b.letter : "#";
        if (!byLetter.has(letter)) {
          byLetter.set(letter, []);
          letters.push(letter);
          letters.sort((a, b) => {
            if (a === "#") return 1;
            if (b === "#") return -1;
            return a.localeCompare(b);
          });
        }
        byLetter.get(letter).unshift(b);
      }
    }
  }

  for (const letter of letters) {
    if (showAll) {
      frag.append(el("div", { className: "letter-sticky", text: letter }));
    }
    for (const b of byLetter.get(letter) || []) {
      frag.append(brandRow(b));
    }
  }

  els.brandList.replaceChildren(frag);
  els.brandList.scrollTop = 0;

  // Only scroll selected into view when it isn't already near the top pinned area
  const selected = els.brandList.querySelector(".row.is-selected");
  if (selected && !selected.classList.contains("is-pinned")) {
    selected.scrollIntoView({ block: "nearest" });
  }
}

function renderProductColumn() {
  if (!STATE.brand) {
    els.productColTitle.textContent = "单品";
    els.productCount.textContent = "";
    els.productList.replaceChildren(
      el("p", { className: "col-placeholder", text: "选择左侧品牌" })
    );
    return;
  }

  const brand = STATE.brandsByName.get(STATE.brand);
  if (!brand) {
    els.productList.replaceChildren(
      el("p", { className: "col-placeholder error", text: `未找到品牌：${STATE.brand}` })
    );
    return;
  }

  const all = brand.products.map((id) => STATE.byId.get(id)).filter(Boolean);
  const list = all.filter(matchProduct).sort((a, b) => {
    const pa = a.price;
    const pb = b.price;
    if (pa == null && pb == null) return 0;
    if (pa == null) return 1;
    if (pb == null) return -1;
    return pa - pb;
  });

  els.productColTitle.textContent = brand.name;
  els.productCount.textContent = `${list.length}/${all.length}`;

  if (!list.length) {
    els.productList.replaceChildren(
      el("p", { className: "col-placeholder", text: "没有符合筛选的单品" })
    );
    return;
  }

  const frag = document.createDocumentFragment();
  for (const p of list) {
    frag.append(
      el(
        "button",
        {
          type: "button",
          className: `row product-row${STATE.productId === p.id ? " is-selected" : ""}`,
          onClick: () => {
            STATE.productId = p.id;
            renderAll();
          },
        },
        [
          el("div", { className: "thumb" }, [lazyImg(p.cover, p.name)]),
          el("span", { className: "row-main" }, [
            el("span", { className: "row-title", text: p.name }),
            el("span", {
              className: "row-sub",
              text:
                [p.type, p.sizeTag, p.priceText].filter(Boolean).join(" · ") || "—",
            }),
          ]),
          el("span", { className: "row-chevron", text: "›" }),
        ]
      )
    );
  }
  els.productList.replaceChildren(frag);

  const selected = els.productList.querySelector(".row.is-selected");
  if (selected) selected.scrollIntoView({ block: "nearest" });
}

function renderDetailColumn() {
  if (!STATE.productId) {
    els.viewerTitle.textContent = "详情";
    els.viewerMeta.replaceChildren();
    els.detailPane.replaceChildren(
      el("p", { className: "col-placeholder", text: "选择单品查看图片" })
    );
    return;
  }

  const p = STATE.byId.get(STATE.productId);
  if (!p) {
    els.viewerTitle.textContent = "详情";
    els.viewerMeta.replaceChildren();
    els.detailPane.replaceChildren(
      el("p", { className: "col-placeholder error", text: `未找到单品：${STATE.productId}` })
    );
    return;
  }

  els.viewerTitle.textContent = p.name;
  els.viewerMeta.replaceChildren(
    ...[
      p.type,
      p.size || p.sizeTag,
      p.boxBarcode && `盒码 ${p.boxBarcode}`,
      p.cartonBarcode && `条码 ${p.cartonBarcode}`,
    ]
      .filter(Boolean)
      .map((text) => el("span", { text }))
  );

  if (!p.images.length) {
    els.detailPane.replaceChildren(
      el("p", { className: "col-placeholder", text: "暂无图片" })
    );
    return;
  }

  let active = 0;
  const frame = el("div", { className: "gallery-frame" });
  const prevBtn = el(
    "button",
    {
      type: "button",
      className: "gallery-nav gallery-prev",
      "aria-label": "上一张",
      onClick: () => show(active - 1),
    },
    "‹"
  );
  const nextBtn = el(
    "button",
    {
      type: "button",
      className: "gallery-nav gallery-next",
      "aria-label": "下一张",
      onClick: () => show(active + 1),
    },
    "›"
  );
  const mainBox = el("div", { className: "gallery-main" }, [prevBtn, frame, nextBtn]);
  const thumbs = el("div", { className: "thumbs" });
  const total = p.images.length;

  const show = (index) => {
    active = ((index % total) + total) % total;
    frame.replaceChildren(lazyImg(p.images[active], p.name));
    prevBtn.hidden = total < 2;
    nextBtn.hidden = total < 2;
    [...thumbs.children].forEach((btn, i) => {
      btn.classList.toggle("is-active", i === active);
    });
    const activeThumb = thumbs.children[active];
    if (activeThumb) activeThumb.scrollIntoView({ block: "nearest", inline: "nearest" });
  };

  p.images.forEach((src, i) => {
    const btn = el("button", {
      type: "button",
      className: i === 0 ? "is-active" : "",
      onClick: () => show(i),
    });
    if (i < 8) {
      btn.append(lazyImg(src, `${p.name} ${i + 1}`));
    } else {
      btn.append(el("span"));
      const io = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) {
            btn.replaceChildren(lazyImg(src, `${p.name} ${i + 1}`));
            io.disconnect();
          }
        },
        { rootMargin: "80px" }
      );
      io.observe(btn);
    }
    thumbs.append(btn);
  });
  show(0);

  els.detailPane.replaceChildren(
    el("div", { className: "detail-inner" }, [mainBox, thumbs])
  );
}

function scopeProductsForToolbar() {
  if (STATE.brand) {
    const brand = STATE.brandsByName.get(STATE.brand);
    if (!brand) return [];
    return brand.products.map((id) => STATE.byId.get(id)).filter(Boolean);
  }
  return [];
}

function renderAll({ skipHash = false } = {}) {
  if (!STATE.catalog) return;
  renderBrandColumn();
  renderProductColumn();
  renderDetailColumn();
  updateToolbar(scopeProductsForToolbar());
  setMobileLevel();
  if (!skipHash) syncHash();
}

function applyRoute() {
  const route = parseRoute();
  if (route.name === "product") {
    const p = STATE.byId.get(route.id);
    STATE.productId = route.id;
    STATE.brand = p ? p.brand : route.id.split("/")[0];
  } else if (route.name === "brand") {
    STATE.brand = route.brand;
    STATE.productId = null;
  } else {
    STATE.brand = null;
    STATE.productId = null;
  }
  renderAll({ skipHash: true });
}

async function loadCatalog() {
  els.brandList.replaceChildren(el("p", { className: "loading", text: "加载目录…" }));
  try {
    const res = await fetch("data/catalog.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    STATE.catalog = data;
    STATE.byId = new Map(data.products.map((p) => [p.id, p]));
    STATE.brandsByName = new Map(data.brands.map((b) => [b.name, b]));
    els.statsMeta.textContent = `${data.brandCount} 品牌 · ${data.productCount} 单品`;
    applyRoute();
  } catch (err) {
    els.brandList.replaceChildren(
      el("p", {
        className: "error",
        text: `无法加载 catalog.json（${err.message}）`,
      })
    );
  }
}

document.getElementById("home-link").addEventListener("click", (e) => {
  e.preventDefault();
  STATE.brand = null;
  STATE.productId = null;
  STATE.letterFilter = "全部";
  STATE.typeFilter = "全部";
  STATE.sizeFilter = "全部";
  renderAll();
});

els.letterBar.addEventListener("click", (e) => {
  const btn = e.target.closest(".letter-btn");
  if (!btn) return;
  const letter = btn.dataset.letter;
  if (!letter) return;

  STATE.letterFilter = letter === STATE.letterFilter ? "全部" : letter;

  if (STATE.brand) {
    const brand = STATE.brandsByName.get(STATE.brand);
    if (
      STATE.letterFilter !== "全部" &&
      brand &&
      brand.letter !== STATE.letterFilter
    ) {
      STATE.brand = null;
      STATE.productId = null;
    }
  }

  if (window.matchMedia("(max-width: 900px)").matches) {
    els.workspace.dataset.level = "brands";
  }

  renderAll({ skipHash: true });
});

document.getElementById("back-products").addEventListener("click", () => {
  STATE.brand = null;
  STATE.productId = null;
  renderAll();
});

document.getElementById("back-detail").addEventListener("click", () => {
  STATE.productId = null;
  renderAll();
});

window.addEventListener("hashchange", () => {
  if (!STATE.catalog) return;
  applyRoute();
});

loadCatalog();
