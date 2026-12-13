"""Reproducible synthetic CSV. No dependencies beyond Python standard library."""
import argparse
import csv
from datetime import date, timedelta
from pathlib import Path
from random import Random

SEED = 1602026
N = 12000
START, END = date(2025, 1, 1), date(2026, 11, 30)
FIELDS = "order_id order_date customer_id customer_segment product_id product_name product_category region sales_channel quantity unit_price_inr unit_cost_inr discount_pct order_status gross_sales_inr discount_amount_inr net_sales_inr total_cost_inr gross_profit_inr".split()
CATALOG = {
    "Electronics": ["USB Hub", "Wireless Mouse", "Keyboard", "Power Bank", "Monitor", "Headset"],
    "Office Supplies": ["Notebook Pack", "Paper Ream", "Desk Organizer", "Pen Set", "Binder Pack", "Label Roll"],
    "Home and Kitchen": ["Storage Box", "Water Bottle", "Cookware Set", "Lunch Box", "Cleaning Kit", "Serving Tray"],
    "Personal Care": ["Hand Wash", "Soap Pack", "Grooming Kit", "Body Lotion", "Shampoo Pack", "Travel Kit"],
    "Industrial Supplies": ["Safety Gloves", "Tool Kit", "Safety Goggles", "Fastener Pack", "Measuring Tape", "Work Light"],
}
def money(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    whole, cents = divmod(abs(paise), 100)
    return f"{sign}{whole}.{cents:02d}"

def generate(path: Path) -> None:
    rng = Random(SEED)
    segments = ["Retail", "Wholesale", "Corporate", "Small Business"]
    customers = [(f"C{i:04d}", rng.choices(segments, [40, 20, 15, 25])[0]) for i in range(1, 801)]
    products = []
    for cat, names in CATALOG.items():
        for name in names:
            base = rng.randint(180, 3200) * 100
            cost_pct = rng.randint(55, 83) if cat != "Electronics" else rng.randint(70, 88)
            products.append((f"P{len(products)+1:03d}", name, cat, base, cost_pct))
    days = [START + timedelta(days=i) for i in range((END-START).days+1)]
    weights = [(1.15 if d.year == 2026 else 1) * (1.35 if d.month in (9,10,11,12) else 1) for d in days]
    dates = sorted(rng.choices(days, weights=weights, k=N))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        for i, d in enumerate(dates, 1):
            cid, segment = rng.choice(customers)
            pid, pname, cat, base, cost_pct = rng.choice(products)
            region = rng.choices(["North","South","East","West","Central"], [22,24,13,27,14])[0]
            channel = rng.choices(["Online","Distributor","Direct Sales","Retail Store"], [32,28,22,18])[0]
            quantity = rng.randint(1, 5) if segment == "Retail" else rng.randint(2, 20)
            price = (base * rng.randint(90,110) + 50) // 100
            cost = (base * cost_pct * rng.randint(94,106) + 5000) // 10000
            discount = rng.choices([0,5,10,15,20,25,30,35], [20,20,25,15,10,5,3,2])[0]
            cancel = 8 if channel == "Online" else 5
            ret = 6 if cat == "Electronics" else 3
            status = rng.choices(["Completed","Cancelled","Returned"], [100-cancel-ret,cancel,ret])[0]
            gross = quantity * price
            disc = (gross * discount + 50) // 100
            net = gross - disc
            total_cost = quantity * cost
            w.writerow([f"O{i:06d}",d.isoformat(),cid,segment,pid,pname,cat,region,channel,quantity,money(price),money(cost),discount,status,money(gross),money(disc),money(net),money(total_cost),money(net-total_cost)])
    print(f"Generated {N:,} synthetic orders: {path}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1]/"data"/"business_sales.csv")
    generate(parser.parse_args().output)
