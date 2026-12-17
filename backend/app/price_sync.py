"""Read-only price sync from the Google Sheets price list.

The sheet is never written to: it is fetched as CSV and translated into price
updates for products that already exist in the catalog. Products, variants,
colors and storages are never created or deleted here - a row that cannot be
resolved against the catalog is reported and ignored.

Supports two sheet formats:
- ID-based (`Pagina Web` tab): columns `ID | Categoria | Condicion | Producto | Almacenamiento | Color | Precio`,
  where `ID` is `P-<product_id>` for single-price products or `V-<variant_id>` for variants.
- Legacy name-based: columns `Equipo | Almacenamiento | Color | Precio`, matching `products.sheet_name`.
"""

import csv
import io
import os
import re
import unicodedata
from urllib.parse import quote

SHEET_ID = os.environ.get("PRICE_SHEET_ID", "1n3XZBGDh41WvZ4KNE4c-7CCVtSNLId00XxniLSrMxsU")
SHEET_NAME = os.environ.get("PRICE_SHEET_NAME", "Pagina Web")
SHEET_GID = os.environ.get("PRICE_SHEET_GID", "")
if SHEET_GID:
    SHEET_CSV_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv&gid={SHEET_GID}"
else:
    SHEET_CSV_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv&sheet={quote(SHEET_NAME)}"

SYNC_INTERVAL_SECONDS = int(os.environ.get("PRICE_SYNC_INTERVAL", "900"))
# The container autostops when idle, so the first sync runs right after boot.
STARTUP_DELAY_SECONDS = int(os.environ.get("PRICE_SYNC_STARTUP_DELAY", "15"))

# Largest relative price change applied automatically; anything bigger is
# reported so a human can confirm it was not a typo in the sheet.
MAX_RELATIVE_CHANGE = 0.4

# Colors are written differently in the sheet and in the catalog (the catalog
# stores some of them as hex). Each group holds equivalent spellings.
COLOR_GROUPS = [
    {"negro", "black", "jet black", "midnight", "midnigth"},
    {"blanco", "white", "starlight", "starligth"},
    {"silver", "plata"},
    {"azul", "blue"},
    {"naranja", "orange"},
    {"morado", "purple"},
    {"rosa", "pink"},
    {"borgona", "burgundy", "#492b30"},
    {"glacier", "glaciar", "#a1bbe6"},
]


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", (value or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace('"', " ").replace("'", " ")
    return re.sub(r"\s+", " ", text).strip()


def normalize_storage(value: str) -> str:
    return normalize(value).replace(" ", "")


def parse_price(value: str) -> int:
    digits = re.sub(r"[^0-9]", "", value or "")
    return int(digits) if digits else 0


def format_price(amount: int) -> str:
    return f"{amount:,}".replace(",", ".")


def parse_available(value: str) -> bool | None:
    norm = normalize(value)
    if norm in ("no", "n", "0", "false", "agotado", "agotada"):
        return False
    if norm in ("", "si", "s", "1", "true", "disponible", "yes"):
        return True
    return None


def colors_match(sheet_color: str, variant_color: str) -> bool:
    a, b = normalize(sheet_color), normalize(variant_color)
    if a == b:
        return True
    return any(a in group and b in group for group in COLOR_GROUPS)


def storage_matches(sheet_storage: str, variant_storage: str, sheet_name: str) -> bool:
    """Compare storages, tolerating catalog labels that carry the screen size.

    The sheet says `iPad AIR 13" M3` + `128gb` while the catalog variant is
    `13" 128GB`, so the extra part of the variant label must appear in the
    sheet's product name.
    """
    wanted = normalize_storage(sheet_storage)
    current = normalize_storage(variant_storage)
    if wanted == current or not wanted:
        return True
    if not current.endswith(wanted):
        return False
    extra = current[: -len(wanted)]
    tokens = re.findall(r"\d+", extra)
    name = normalize(sheet_name)
    return bool(tokens) and all(token in name for token in tokens)


def parse_sheet(csv_text: str) -> list[dict]:
    rows = []
    reader = csv.reader(io.StringIO(csv_text))
    header = None
    col_map: dict[str, int] = {}
    for index, raw in enumerate(reader):
        if index == 0:
            header = [normalize(cell.lstrip("\ufeff")) for cell in raw]
            col_map = {name: i for i, name in enumerate(header) if name}
            continue
        if "id" in col_map and "precio" in col_map:
            def cell(key: str) -> str:
                idx = col_map.get(key)
                return raw[idx].strip() if idx is not None and idx < len(raw) else ""

            target_id = cell("id")
            price = parse_price(cell("precio"))
            raw_name = cell("producto") or cell("equipo") or cell("nombre")
            has_disponible = "disponible" in col_map
            raw_disp = cell("disponible") if has_disponible else ""
            in_stock = parse_available(raw_disp) if has_disponible else None
            if not target_id and not raw_name:
                continue
            if not price and not raw_disp:
                continue
            name = raw_name or target_id
            color = cell("color")
            rows.append({
                "row": index + 1,
                "id_mode": True,
                "target_id": target_id,
                "name": name,
                "storage": cell("almacenamiento"),
                "colors": [c.strip() for c in color.split(",") if c.strip()],
                "price": price,
                "in_stock": in_stock,
                "raw_disponible": raw_disp if has_disponible else None,
            })
            continue
        if len(raw) < 4:
            continue
        name, storage, color, price = raw[0], raw[1], raw[2], raw[3]
        if not name.strip() or not parse_price(price):
            continue
        rows.append({
            "row": index + 1,
            "name": name.strip(),
            "storage": storage.strip(),
            "colors": [c.strip() for c in color.split(",") if c.strip()],
            "price": parse_price(price),
        })
    return rows


def sheet_names_of(product: dict) -> list[str]:
    return [normalize(n) for n in (product.get("sheet_name") or "").split(";") if normalize(n)]


def build_plan(sheet_rows: list[dict], products: list[dict]) -> dict:
    """Translate sheet rows into price updates against the current catalog."""
    products_by_id = {p["id"]: p for p in products}
    variants_by_id: dict[int, tuple[dict, dict]] = {}
    by_sheet_name: dict[str, list[dict]] = {}
    for product in products:
        for name in sheet_names_of(product):
            by_sheet_name.setdefault(name, []).append(product)
        for variant in (product.get("variants") or []):
            if variant.get("active", True):
                variants_by_id[variant["id"]] = (product, variant)

    updates: list[dict] = []
    skipped: list[dict] = []
    single_price_rows: dict[int, list[dict]] = {}

    for row in sheet_rows:
        target_id = (row.get("target_id") or "").strip().upper()
        if row.get("id_mode") or target_id:
            if not target_id:
                skipped.append({**row, "reason": "falta el ID (usa P-<id> o V-<id>)"})
                continue
            if row.get("raw_disponible") and row.get("in_stock") is None:
                skipped.append({**row, "reason": f"valor invalido en Disponible: '{row['raw_disponible']}' (usa SI o NO)"})
                continue
            m = re.fullmatch(r"([PV])-(\d+)", target_id)
            if not m:
                skipped.append({**row, "reason": f"ID invalido '{target_id}' (usa P-<id> o V-<id>)"})
                continue
            kind_code, num_str = m.group(1), m.group(2)
            num_id = int(num_str)
            if kind_code == "P":
                product = products_by_id.get(num_id)
                if not product:
                    skipped.append({**row, "reason": f"ID {target_id} no encontrado en la pagina"})
                    continue
                active_variants = [v for v in (product.get("variants") or []) if v.get("active", True)]
                if active_variants:
                    skipped.append({**row, "reason": f"{product['name']}: tiene variantes, usa su ID V-..."})
                    continue
                cur_price = (product.get("price") or "").strip()
                new_price = format_price(row["price"]) if row["price"] else ""
                cur_stock = bool(product.get("in_stock", True))
                new_stock = row["in_stock"] if row.get("in_stock") is not None else cur_stock
                updates.append({
                    "kind": "product",
                    "product_id": product["id"],
                    "product_name": product["name"],
                    "variant_id": None,
                    "storage": row["storage"],
                    "color": "",
                    "current": cur_price if cur_stock else "AGOTADO",
                    "current_price": cur_price,
                    "new": (new_price or cur_price) if new_stock else "AGOTADO",
                    "new_price": new_price,
                    "current_in_stock": cur_stock,
                    "new_in_stock": new_stock,
                    "row": row["row"],
                })
            else:
                pair = variants_by_id.get(num_id)
                if not pair:
                    skipped.append({**row, "reason": f"ID {target_id} no encontrado en la pagina"})
                    continue
                product, variant = pair
                cur_price = (variant.get("price") or "").strip()
                new_price = format_price(row["price"]) if row["price"] else ""
                cur_stock = bool(variant.get("in_stock", True))
                new_stock = row["in_stock"] if row.get("in_stock") is not None else cur_stock
                updates.append({
                    "kind": "variant",
                    "product_id": product["id"],
                    "product_name": product["name"],
                    "variant_id": variant["id"],
                    "storage": variant["storage"],
                    "color": variant["color"],
                    "current": cur_price if cur_stock else "AGOTADO",
                    "current_price": cur_price,
                    "new": (new_price or cur_price) if new_stock else "AGOTADO",
                    "new_price": new_price,
                    "current_in_stock": cur_stock,
                    "new_in_stock": new_stock,
                    "row": row["row"],
                })
            continue

        matched = by_sheet_name.get(normalize(row["name"]), [])
        if not matched:
            skipped.append({**row, "reason": "no esta publicado en la pagina"})
            continue
        if len(matched) > 1:
            skipped.append({
                **row,
                "reason": "hay " + str(len(matched)) + " productos con ese nombre de hoja",
            })
            continue
        product = matched[0]
        variants = [v for v in (product.get("variants") or []) if v.get("active", True)]

        if not variants:
            single_price_rows.setdefault(product["id"], []).append(row)
            continue

        # Variants that only differ by storage keep an empty color, so the colors
        # listed in the sheet share one price and must not be matched.
        has_colors = any((v.get("color") or "").strip() for v in variants)
        for color in (row["colors"] if has_colors and row["colors"] else [""]):
            matches = [
                v for v in variants
                if storage_matches(row["storage"], v["storage"], row["name"])
                and (not color or colors_match(color, v["color"]))
            ]
            if not matches:
                skipped.append({
                    **row,
                    "reason": f"{product['name']}: no hay variante {row['storage'] or 's/alm'} / {color or 's/color'}",
                })
                continue
            for variant in matches:
                updates.append({
                    "kind": "variant",
                    "product_id": product["id"],
                    "product_name": product["name"],
                    "variant_id": variant["id"],
                    "storage": variant["storage"],
                    "color": variant["color"],
                    "current": (variant["price"] or "").strip(),
                    "new": format_price(row["price"]),
                    "row": row["row"],
                })

    # Products without variants carry a single price field.
    products_by_id = {p["id"]: p for p in products}
    for product_id, rows in single_price_rows.items():
        product = products_by_id[product_id]
        options = [normalize_storage(o) for o in (product.get("storage_options") or [])]
        usable = []
        for r in rows:
            if r["storage"] and options and normalize_storage(r["storage"]) not in options:
                skipped.append({**r, "reason": f"{product['name']}: en la pagina no existe {r['storage']}"})
            else:
                usable.append(r)
        if not usable:
            continue
        prices = {r["price"] for r in usable}
        if len(prices) > 1:
            for r in usable:
                skipped.append({
                    **r,
                    "reason": f"{product['name']}: la hoja trae {len(prices)} precios distintos y el producto no tiene variantes",
                })
            continue
        row = usable[0]
        updates.append({
            "kind": "product",
            "product_id": product["id"],
            "product_name": product["name"],
            "variant_id": None,
            "storage": row["storage"],
            "color": "",
            "current": (product.get("price") or "").strip(),
            "new": format_price(row["price"]),
            "row": row["row"],
        })

    by_target: dict[tuple, list[dict]] = {}
    for update in updates:
        by_target.setdefault((update["product_id"], update["variant_id"]), []).append(update)

    changes, needs_review, unchanged = [], [], []
    for group in by_target.values():
        if len({(u.get("new_price", u["new"]), u.get("new_in_stock")) for u in group}) > 1:
            rows = ", ".join(str(u["row"]) for u in group)
            skipped.append({
                "row": group[0]["row"],
                "name": group[0]["product_name"],
                "storage": group[0]["storage"],
                "colors": [group[0]["color"]] if group[0]["color"] else [],
                "price": 0,
                "reason": f"filas {rows} de la hoja dan valores distintos para la misma variante",
            })
            continue
        update = group[0]
        current = parse_price(update.get("current_price", update["current"]))
        new = parse_price(update.get("new_price", update["new"]))
        price_changed = bool(new and current != new)
        stock_changed = (
            update.get("new_in_stock") is not None
            and update.get("current_in_stock") is not None
            and update["new_in_stock"] != update["current_in_stock"]
        )
        if not price_changed and not stock_changed:
            unchanged.append(update)
        elif price_changed and current and abs(new - current) / current > MAX_RELATIVE_CHANGE:
            needs_review.append(update)
        else:
            changes.append(update)

    return {
        "changes": changes,
        "needs_review": needs_review,
        "unchanged": unchanged,
        "skipped": skipped,
    }
