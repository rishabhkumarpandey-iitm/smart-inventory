import sqlite3, math, csv, io, os
from flask import Flask, render_template, request, redirect, url_for, flash, g, Response

app = Flask(__name__)
app.secret_key = "hackathon-secret"
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "store.db")

SEED = [
    ("Milk 1L", 24, 28, 10, [60,62,58,65,63,66,64,68]),
    ("Bread", 30, 40, 8, [30,28,32,31,33,30,34,32]),
    ("Eggs (tray)", 150, 180, 5, [12,14,13,15,14,16,15,17]),
    ("Rice 1kg", 55, 65, 20, [20,22,21,19,23,22,24,22]),
    ("Cooking Oil 1L", 120, 140, 12, [10,11,9,12,10,11,12,10]),
    ("Sugar 1kg", 42, 48, 15, [18,17,19,18,20,19,18,19]),
    ("Biscuits", 8, 10, 40, [80,85,90,88,95,100,98,105]),
    ("Chips", 15, 20, 25, [50,48,55,52,60,58,62,65]),
    ("Cold Drink 500ml", 30, 40, 18, [40,42,45,50,55,52,58,60]),
    ("Instant Noodles", 12, 15, 100, [30,28,25,22,20,18,15,12]),
    ("Soap", 28, 35, 30, [8,7,9,6,7,5,6,5]),
    ("Shampoo Sachet", 2, 3, 200, [150,160,155,170,165,180,175,190]),
    ("Tea 250g", 95, 110, 6, [14,15,13,16,15,17,16,18]),
    ("Detergent 1kg", 80, 95, 25, [6,5,7,5,4,5,4,3]),
    ("Chocolate Bar", 18, 25, 10, [25,27,30,28,32,35,33,38]),
    ("Notebook", 25, 35, 40, [4,3,5,2,3,2,2,1]),
]

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(e=None):
    db = g.pop("db", None)
    if db:
        db.close()

def init_db():
    db = sqlite3.connect(DB)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, cost REAL NOT NULL, price REAL NOT NULL, stock INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS sales(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL, week INTEGER NOT NULL, units INTEGER NOT NULL,
        FOREIGN KEY(product_id) REFERENCES products(id));
    """)
    if db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        for name, cost, price, stock, weekly in SEED:
            cur = db.execute("INSERT INTO products(name,cost,price,stock) VALUES(?,?,?,?)",
                             (name, cost, price, stock))
            for w, u in enumerate(weekly, 1):
                db.execute("INSERT INTO sales(product_id,week,units) VALUES(?,?,?)",
                           (cur.lastrowid, w, u))
    db.commit()
    db.close()

def build_plan(budget, min_roi, buffer):
    db = get_db()
    products = db.execute("SELECT * FROM products").fetchall()
    candidates, skipped = [], []

    for p in products:
        rows = db.execute("SELECT units FROM sales WHERE product_id=? ORDER BY week DESC LIMIT 8",
                          (p["id"],)).fetchall()
        units = [r["units"] for r in rows]
        last4 = units[:4]
        weights = [4, 3, 2, 1][:len(last4)]
        demand = sum(u * w for u, w in zip(last4, weights)) / sum(weights) if last4 else 0

        trend = "steady"
        if len(units) >= 4:
            recent, older = sum(units[:2]) / 2, sum(units[2:4]) / 2
            if older > 0 and recent > older * 1.10:
                trend = "rising"
            elif older > 0 and recent < older * 0.90:
                trend = "falling"

        target = math.ceil(demand * (1 + buffer))
        shortfall = max(0, target - p["stock"])
        margin = p["price"] - p["cost"]
        roi = (margin / p["cost"] * 100) if p["cost"] else 0
        cover = (p["stock"] / demand) if demand > 0 else 99

        item = dict(id=p["id"], name=p["name"], stock=p["stock"], cost=p["cost"], demand=demand,
                    trend=trend, target=target, shortfall=shortfall, margin=margin,
                    roi=roi, cover=cover, buy=0, spend=0, profit=0, status="", reason="")

        if shortfall == 0:
            item["status"] = "Skip"
            if cover > 4:
                item["reason"] = (f"Overstocked: {cover:.1f} weeks of stock. "
                                  f"₹{p['stock'] * p['cost']:,.0f} of cash is blocked.")
            else:
                item["reason"] = "Current stock already covers next week's demand."
            skipped.append(item)
        elif roi < min_roi:
            item["status"] = "Skip"
            item["reason"] = f"Return of {roi:.0f}% is below your minimum of {min_roi:.0f}%."
            skipped.append(item)
        else:
            candidates.append(item)

    candidates.sort(key=lambda x: x["roi"], reverse=True)
    full_need = sum(c["shortfall"] * c["cost"] for c in candidates)
    left = budget

    for c in candidates:
        affordable = int(left // c["cost"]) if c["cost"] > 0 else 0
        buy = min(c["shortfall"], affordable)
        c["buy"], c["spend"] = buy, buy * c["cost"]
        left -= c["spend"]
        extra_sold = max(0, min(c["stock"] + buy, c["demand"]) - min(c["stock"], c["demand"]))
        c["profit"] = extra_sold * c["margin"]
        if buy == c["shortfall"]:
            c["status"] = "Buy"
        elif buy > 0:
            c["status"] = "Partial"
        else:
            c["status"] = "No budget"
        c["reason"] = (f"Sells ~{c['demand']:.0f}/week ({c['trend']}), stock lasts "
                       f"{c['cover']:.1f} weeks. Earns {c['roi']:.0f}% on every rupee.")

    spent = budget - left
    profit = sum(c["profit"] for c in candidates)
    all_items = candidates + skipped
    summary = dict(
        budget=budget, spent=spent, left=left, profit=profit,
        roi=(profit / spent * 100) if spent else 0,
        full_need=full_need,
        blocked=sum(i["stock"] * i["cost"] for i in all_items if i["cover"] > 4),
        risk=[i["name"] for i in candidates if i["cover"] < 1 and i["buy"] < i["shortfall"]],
        lowmargin=[i["name"] for i in skipped if i["cover"] < 1 and i["shortfall"] > 0],
    )
    return dict(candidates=candidates, skipped=skipped, summary=summary)

def investment_curve(min_roi, buffer, full_need):
    top = max(full_need, 1)
    points = []
    for i in range(13):
        b = top * i / 12
        plan = build_plan(b, min_roi, buffer)
        points.append([round(b), round(plan["summary"]["profit"])])
    max_profit = points[-1][1]
    best = next((p for p in points if p[1] >= 0.9 * max_profit), points[-1])
    return points, best


def read_params(src):
    budget = src.get("budget", 5000, type=float)
    min_roi = src.get("min_roi", 15, type=float)
    buffer = src.get("buffer", 20, type=float)
    if budget < 0 or min_roi < 0 or buffer < 0:
        return 5000, 15, 20, True
    return budget, min_roi, buffer, False

@app.route("/export.csv")
def export_csv():
    budget, min_roi, buffer, _ = read_params(request.args)
    plan = build_plan(budget, min_roi, buffer / 100)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Product", "Quantity to buy", "Cost per unit (Rs)", "Total (Rs)"])
    for c in plan["candidates"]:
        if c["buy"] > 0:
            w.writerow([c["name"], c["buy"], c["cost"], c["spend"]])
    w.writerow(["TOTAL", "", "", plan["summary"]["spent"]])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=shopping_list.csv"})

@app.route("/apply", methods=["POST"])
def apply_plan():
    budget, min_roi, buffer, _ = read_params(request.form)
    plan = build_plan(budget, min_roi, buffer / 100)
    db = get_db()
    n = 0
    for c in plan["candidates"]:
        if c["buy"] > 0:
            db.execute("UPDATE products SET stock = stock + ? WHERE id = ?", (c["buy"], c["id"]))
            n += 1
    db.commit()
    flash(f"Plan applied: stock updated for {n} products (spent Rs {plan['summary']['spent']:,.0f}).")
    return redirect(url_for("index", budget=budget, min_roi=min_roi, buffer=buffer))

@app.route("/reset", methods=["POST"])
def reset():
    db = get_db()
    db.execute("DELETE FROM sales")
    db.execute("DELETE FROM products")
    db.commit()
    init_db()
    flash("Demo data restored.")
    return redirect(url_for("index"))

@app.route("/")
def index():
    budget = request.args.get("budget", 5000, type=float)
    min_roi = request.args.get("min_roi", 15, type=float)
    buffer = request.args.get("buffer", 20, type=float)
    if budget < 0 or min_roi < 0 or buffer < 0:
        flash("Values cannot be negative. Using defaults.")
        budget, min_roi, buffer = 5000, 15, 20
    plan = build_plan(budget, min_roi, buffer / 100)
    curve, best = investment_curve(min_roi, buffer / 100, plan["summary"]["full_need"])
    return render_template("index.html", plan=plan, budget=budget, min_roi=min_roi,
                           buffer=buffer, curve=curve, best=best)

@app.route("/products", methods=["GET", "POST"])
def products():
    db = get_db()
    if request.method == "POST":
        try:
            name = request.form["name"].strip()
            cost = float(request.form["cost"])
            price = float(request.form["price"])
            stock = int(request.form["stock"])
            weekly = int(request.form["weekly"])
            if not name or cost <= 0 or price <= cost or stock < 0 or weekly < 0:
                raise ValueError
        except (ValueError, KeyError):
            flash("Invalid input. Selling price must be higher than cost price.")
            return redirect(url_for("products"))
        cur = db.execute("INSERT INTO products(name,cost,price,stock) VALUES(?,?,?,?)",
                         (name, cost, price, stock))
        for w in range(1, 9):
            db.execute("INSERT INTO sales(product_id,week,units) VALUES(?,?,?)",
                       (cur.lastrowid, w, weekly))
        db.commit()
        flash(f"Added {name}.")
        return redirect(url_for("products"))
    rows = db.execute("SELECT * FROM products ORDER BY name").fetchall()
    return render_template("products.html", rows=rows)

@app.route("/delete/<int:pid>", methods=["POST"])
def delete(pid):
    db = get_db()
    db.execute("DELETE FROM sales WHERE product_id=?", (pid,))
    db.execute("DELETE FROM products WHERE id=?", (pid,))
    db.commit()
    flash("Product deleted.")
    return redirect(url_for("products"))

# Create tables and sample data on every start (also works with `flask run`)
init_db()

if __name__ == "__main__":
    app.run(debug=True)
