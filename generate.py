import random
from datetime import date, timedelta
import pandas as pd

# ---- settings ----
ROWS = 2000
SEED = 42
MISSING_RATE = 0.05      # per cell
OTHER_RATE = 0.02        # typos / formats / outliers, per cell
DUPLICATE_RATE = 0.03
LABEL_FLIP_RATE = 0.03
OUT_DIR = "."
# ------------------

random.seed(SEED)
cities = {"Chennai": ("Tamil Nadu", "600001"), "Bengaluru": ("Karnataka", "560001"),
          "Mumbai": ("Maharashtra", "400001"), "Hyderabad": ("Telangana", "500001"),
          "Kochi": ("Kerala", "682001"), "Kolkata": ("West Bengal", "700001"),
          "Pune": ("Maharashtra", "411001"), "Jaipur": ("Rajasthan", "302001")}
products = {"Headphones": ("Electronics", 1999), "Keyboard": ("Electronics", 1299),
            "Backpack": ("Accessories", 999), "Water Bottle": ("Home", 399),
            "Running Shoes": ("Footwear", 2499), "T-Shirt": ("Clothing", 499),
            "Desk Lamp": ("Home", 899), "Jeans": ("Clothing", 1499)}
first = "Arun Priya Karthik Divya Rahul Sneha Vikram Anjali Imran Meera Joseph Lakshmi".split()
last = "Kumar Sharma Nair Iyer Reddy Das Khan Thomas Patel Menon".split()

rows = []
for i in range(ROWS):
    name = f"{random.choice(first)} {random.choice(last)}"
    city = random.choice(list(cities))
    product = random.choice(list(products))
    qty = random.randint(1, 5)
    rating = random.randint(1, 5)
    days = random.randint(1, 12)
    p_return = 0.05 + (0.45 if rating <= 2 else 0) + (0.25 if days > 8 else 0)
    rows.append({
        "order_id": f"ORD{i+1:05d}", "customer_name": name,
        "email": f"{name.lower().replace(' ', '.')}{i}@example.com",
        "age": random.randint(18, 65), "city": city, "state": cities[city][0],
        "pincode": cities[city][1], "order_date": (date(2026, 1, 1) + timedelta(random.randint(0, 333))).isoformat(),
        "product": product, "category": products[product][0], "unit_price": products[product][1],
        "quantity": qty, "total_amount": products[product][1] * qty,
        "delivery_days": days, "rating": rating,
        "returned": "yes" if random.random() < p_return else "no"})

clean = pd.DataFrame(rows).astype(str)
dirty = clean.copy()
log = []

# columns whose true value can be worked out from other columns
derivable = {"city", "state", "pincode", "category", "unit_price", "total_amount", "product", "quantity"}

def typo(v):
    if len(v) < 3: return v + v[-1]
    i = random.randrange(len(v) - 1)
    return v[:i] + v[i+1] + v[i] + v[i+2:]

def change(r, col, new, kind):
    old = clean.at[r, col]
    if new == old: return
    dirty.at[r, col] = new
    log.append({"order_id": clean.at[r, "order_id"], "row_type": "original", "column": col,
                "error_type": kind, "dirty_value": new, "clean_value": old,
                "possibly_derivable": col in derivable if kind == "missing" else ""})

for r in clean.index:
    for col in clean.columns.drop(["order_id", "returned"]):
        x = random.random()
        v = clean.at[r, col]
        if x < MISSING_RATE:
            change(r, col, random.choice(["", "", "N/A", "null", "?"]), "missing")
        elif x < MISSING_RATE + OTHER_RATE:
            if col in ("city", "state", "product", "category", "customer_name"):
                if random.random() < 0.5: change(r, col, typo(v), "typo")
                else: change(r, col, random.choice([v.upper(), v.lower(), f"  {v} "]), "format")
            elif col == "order_date":
                change(r, col, date.fromisoformat(v).strftime("%d/%m/%Y"), "format")
            elif col in ("age", "quantity", "delivery_days", "total_amount", "unit_price"):
                change(r, col, str(int(v) * random.choice([-1, 100])), "outlier")
            elif col == "rating":
                change(r, col, random.choice(["0", "9", "11"]), "invalid")
            elif col == "email":
                change(r, col, v.replace("@", ""), "invalid")
    if random.random() < LABEL_FLIP_RATE:
        change(r, "returned", "no" if clean.at[r, "returned"] == "yes" else "yes", "wrong_label")

# duplicates: copies of dirty rows, half of them with a small difference
dups = dirty.sample(frac=DUPLICATE_RATE, random_state=SEED).copy()
for n, r in enumerate(dups.index):
    kind = "exact_duplicate"
    if n % 2:
        dups.at[r, "customer_name"] = dups.at[r, "customer_name"].upper() + " "
        kind = "near_duplicate"
    log.append({"order_id": clean.at[r, "order_id"], "row_type": "added_copy", "column": "*",
                "error_type": kind, "dirty_value": "", "clean_value": "", "possibly_derivable": ""})
dirty = pd.concat([dirty, dups]).sample(frac=1, random_state=SEED).reset_index(drop=True)

clean.to_csv(f"{OUT_DIR}/clean.csv", index=False)
dirty.to_csv(f"{OUT_DIR}/dirty.csv", index=False)
log = pd.DataFrame(log)
log.to_csv(f"{OUT_DIR}/error_log.csv", index=False)
print(len(clean), len(dirty))
print(log.error_type.value_counts())