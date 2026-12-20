"""
Copperleaf Pizza Co. - synthetic demand-planning dataset (fictional 8-location pizza chain).
NO real data is used. Patterns come only from rough, rounded descriptions.
Run:  python generate_data.py   (seed fixed -> same output every run)
"""
import numpy as np
import pandas as pd
from pathlib import Path

SEED = 42
rng = np.random.default_rng(SEED)
OUT = Path(__file__).parent / "output"
OUT.mkdir(exist_ok=True)

START, END = "2024-12-01", "2026-11-30"
dates = pd.date_range(START, END, freq="D")
D = len(dates)

# ------------------------------------------------------------------ locations
locations = pd.DataFrame({
    "location_id": [f"L{i:02d}" for i in range(1, 9)],
    "location_name": [f"Location {i}" for i in range(1, 9)],
    "size_factor": [1.25, 1.10, 1.00, 0.95, 0.90, 0.85, 0.80, 0.75],
})
L = len(locations)
loc_factor = locations["size_factor"].to_numpy()

# ------------------------------------------------------------------ ingredients
ing_rows = [
    # id, name, unit, unit_cost, supplier, lead_time_days, shelf_life_days, case_size
    ("D_S", "Dough ball - small", "each", 0.45, "Main Distributor", 2, 7, 24),
    ("D_M", "Dough ball - medium", "each", 0.60, "Main Distributor", 2, 7, 24),
    ("D_L", "Dough ball - large", "each", 0.80, "Main Distributor", 2, 7, 24),
    ("D_XL", "Dough ball - x-large", "each", 1.00, "Main Distributor", 2, 7, 24),
    ("GF_CRUST", '12" cauliflower crust (frozen)', "each", 2.75, "Main Distributor", 2, 60, 12),
    ("MOZZ", "Mozzarella, shredded", "lb", 3.20, "Main Distributor", 2, 14, 20),
    ("FETA", "Feta, crumbled", "lb", 5.50, "Main Distributor", 2, 21, 5),
    ("RICOTTA", "Ricotta", "lb", 3.40, "Main Distributor", 2, 10, 5),
    ("SAUCE", "Pizza sauce", "lb", 1.10, "Main Distributor", 2, 10, 30),
    ("BBQ", "BBQ sauce", "lb", 1.60, "Main Distributor", 2, 30, 8),
    ("GARLIC_BTR", "Garlic butter", "lb", 2.60, "Main Distributor", 2, 14, 5),
    ("PEPP", "Pepperoni", "lb", 4.80, "Main Distributor", 2, 21, 10),
    ("SAUS", "Italian sausage", "lb", 3.90, "Main Distributor", 2, 9, 10),
    ("CHICK", "Grilled chicken", "lb", 4.50, "Main Distributor", 2, 7, 5),
    ("VEG_MIX", "Prepped veg (peppers/onions/mushrooms)", "lb", 2.20, "Main Distributor", 2, 7, 10),
    ("OLIVES", "Black olives", "lb", 2.80, "Main Distributor", 2, 21, 6),
    ("LETTUCE", "Romaine, chopped", "lb", 1.90, "Main Distributor", 2, 8, 10),
    ("TOMATO", "Tomatoes, diced", "lb", 1.70, "Main Distributor", 2, 7, 5),
    ("LASAGNA", "Lasagna portion (prepared)", "each", 3.10, "Main Distributor", 2, 7, 6),
]
ingredients = pd.DataFrame(ing_rows, columns=[
    "ingredient_id", "ingredient_name", "unit", "unit_cost", "supplier",
    "lead_time_days", "shelf_life_days", "case_size"])
ING = list(ingredients["ingredient_id"])
ing_idx = {k: n for n, k in enumerate(ING)}
G = len(ING)

# ------------------------------------------------------------------ menu items (avg daily units / location)
items = [
    # id, name, category, price, base_daily_units, launch_date, seasonal
    ("I01", "Small Build Your Own Pizza", "Build Your Own Pizza", 11.99, 10, None),
    ("I02", "Medium Build Your Own Pizza", "Build Your Own Pizza", 14.99, 10, None),
    ("I03", "Large Build Your Own Pizza", "Build Your Own Pizza", 17.99, 10, None),
    ("I04", "X-Large Build Your Own Pizza", "Build Your Own Pizza", 20.99, 10, None),
    ("I05", "Supreme Pizza (Large)", "Specialty Pizza", 21.99, 8, None),
    ("I06", "Build Your Own Calzone", "Calzone", 12.99, 5, None),
    ("I07", "Large Greek Salad", "Salad", 10.99, 5, None),
    ("I08", "Small Cheese Bread", "Sides", 6.99, 5, None),
    ("I09", '12" GF Cauliflower Crust - Build Your Own', "Gluten-Free Pizza", 15.99, 5, None),
    ("I10", "Lasagna", "Pasta", 13.99, 4, None),
    ("I11", "Medium Holiday Combo", "Seasonal Combo", 24.99, 3, None),
    ("I12", "BOGO50 Large Pizza (2 pizzas)", "Value Deal", 26.99, 5, None),
    ("I13", "White Pizza (Large)", "Specialty Pizza", 18.99, 3, None),
    ("I14", '12" GF Cauliflower Crust - Specialty/Gourmet', "Gluten-Free Pizza", 18.99, 4, "2026-06-01"),
    ("I15", "BBQ Chicken Pizza (Large)", "Specialty Pizza", 19.99, 3, None),
    ("I16", "Lunch Combo (Mon-Thu 11am-2pm)", "Lunch Combo", 9.99, 8, None),
]
menu = pd.DataFrame(items, columns=["item_id", "item_name", "category", "list_price",
                                    "_base_units", "launch_date"])
menu["seasonal_window"] = np.select([menu["item_id"] == "I11", menu["item_id"] == "I16"],
                                    ["Nov 1 - Dec 31", "Mon-Thu, 11am-2pm"], "")
ITEMS = list(menu["item_id"])
item_idx = {k: n for n, k in enumerate(ITEMS)}
I = len(ITEMS)
base_units = menu["_base_units"].to_numpy(float)

# ------------------------------------------------------------------ recipes (bill of materials)
byo = {"MOZZ": .45, "SAUCE": .35, "PEPP": .08, "SAUS": .05, "VEG_MIX": .08}
def scale(rec, f): return {k: round(v * f, 3) for k, v in rec.items()}
recipes = {
    "I01": {"D_S": 1, **scale(byo, .55)},
    "I02": {"D_M": 1, **scale(byo, .75)},
    "I03": {"D_L": 1, **byo},
    "I04": {"D_XL": 1, **scale(byo, 1.3)},
    "I05": {"D_L": 1, "MOZZ": .45, "SAUCE": .35, "PEPP": .12, "SAUS": .12, "VEG_MIX": .20, "OLIVES": .06},
    "I06": {"D_M": 1, "MOZZ": .30, "RICOTTA": .15, "SAUCE": .15, "PEPP": .06, "SAUS": .04, "VEG_MIX": .05},
    "I07": {"LETTUCE": .50, "TOMATO": .15, "FETA": .12, "OLIVES": .06, "VEG_MIX": .08},
    "I08": {"D_S": 1, "MOZZ": .20, "GARLIC_BTR": .06},
    "I09": {"GF_CRUST": 1, "MOZZ": .30, "SAUCE": .20, "PEPP": .05, "VEG_MIX": .06},
    "I10": {"LASAGNA": 1, "MOZZ": .10},
    "I11": {"D_M": 1, "D_S": 1, "MOZZ": .55, "SAUCE": .25, "PEPP": .08, "SAUS": .08, "GARLIC_BTR": .06},
    "I12": {"D_L": 2, **scale(byo, 2)},
    "I13": {"D_L": 1, "MOZZ": .45, "RICOTTA": .25, "GARLIC_BTR": .08, "VEG_MIX": .05},
    "I14": {"GF_CRUST": 1, "MOZZ": .30, "SAUCE": .20, "PEPP": .08, "SAUS": .06, "VEG_MIX": .10, "OLIVES": .03},
    "I15": {"D_L": 1, "MOZZ": .45, "BBQ": .25, "CHICK": .20, "VEG_MIX": .06},
    "I16": {"D_S": 1, "MOZZ": .25, "SAUCE": .19, "PEPP": .04, "VEG_MIX": .03, "LETTUCE": .15, "TOMATO": .04},
}
bom = np.zeros((I, G))
bom_rows = []
for it, rec in recipes.items():
    for ing, q in rec.items():
        bom[item_idx[it], ing_idx[ing]] = q
        bom_rows.append((it, ing, q, ingredients.set_index("ingredient_id").loc[ing, "unit"]))
bom_df = pd.DataFrame(bom_rows, columns=["item_id", "ingredient_id", "qty_per_item", "unit"])

# ------------------------------------------------------------------ calendar
cal = pd.DataFrame({"date": dates})
cal["day_of_week"] = cal["date"].dt.day_name()
dow = cal["date"].dt.dayofweek.to_numpy()            # Mon=0
# Thu -> Fri/Sat = +50% sales (given). Other weekdays assumed.
FRI_SAT = 1.52   # tuned so total Fri sales ~ +50% vs Thu after the Mon-Thu lunch combo
dow_mult = np.array([0.80, 0.85, 0.90, 1.00, FRI_SAT, FRI_SAT, 1.00])
dow_mult = dow_mult / dow_mult.mean()
# Busiest: Dec (1st), Mar (2nd), then Jan, Feb, Oct. Slowest: Jul, Aug, Sep (given). Apr-Jun, Nov in between (assumed).
mon_mult = {1: 1.12, 2: 1.11, 3: 1.19, 4: 1.00, 5: .97, 6: .95, 7: .82,
            8: .84, 9: .86, 10: 1.02, 11: .95, 12: 1.27}
m_arr = cal["date"].dt.month.map(mon_mult).to_numpy()
m_arr = m_arr / np.mean(list(mon_mult.values()))

holidays = {
    "2024-12-24": ("Christmas Eve", .70), "2024-12-25": ("Christmas Day - closed", 0),
    "2024-12-31": ("New Year's Eve", 1.30), "2025-01-01": ("New Year's Day", .85),
    "2025-02-09": ("Super Bowl Sunday", 1.60), "2025-04-20": ("Easter Sunday", .60),
    "2025-05-11": ("Mother's Day", .85), "2025-07-04": ("Independence Day", .75),
    "2025-10-31": ("Halloween", 1.25), "2025-11-26": ("Day before Thanksgiving", 1.15),
    "2025-11-27": ("Thanksgiving", .35), "2025-12-24": ("Christmas Eve", .70),
    "2025-12-25": ("Christmas Day - closed", 0), "2025-12-31": ("New Year's Eve", 1.30),
    "2026-01-01": ("New Year's Day", .85), "2026-02-08": ("Super Bowl Sunday", 1.60),
    "2026-04-05": ("Easter Sunday", .60), "2026-05-10": ("Mother's Day", .85),
    "2026-07-04": ("Independence Day", .75), "2026-10-31": ("Halloween", 1.25),
    "2026-11-25": ("Day before Thanksgiving", 1.15), "2026-11-26": ("Thanksgiving", .35),
}
ds = cal["date"].dt.strftime("%Y-%m-%d")
cal["holiday_name"] = ds.map(lambda d: holidays.get(d, ("", 1))[0])
cal["holiday_flag"] = (cal["holiday_name"] != "").astype(int)
hol_mult = ds.map(lambda d: holidays.get(d, ("", 1))[1]).to_numpy(float)

# College football game days: ~7 home Saturdays Sep-Nov (+20%), rivalry game last Sat of Nov (+35%)
game = np.zeros(D)
for yr in (2025, 2026):
    sats = cal[(cal["date"].dt.year == yr) & (cal["date"].dt.month.isin([9, 10, 11])) & (dow == 5)].index
    picks = rng.choice(sats[:-1], size=7, replace=False)
    game[picks] = 1.20
    game[sats[-1]] = 1.35
cal["game_day_flag"] = (game > 0).astype(int)
game_mult = np.where(game > 0, game, 1.0)

doy = cal["date"].dt.dayofyear.to_numpy()
temp = 62 - 19 * np.cos(2 * np.pi * (doy - 15) / 365) + rng.normal(0, 6, D)
cal["weather_temp_f"] = temp.round(0).astype(int)
rain = rng.random(D) < 0.30
cal["rain_flag"] = rain.astype(int)
rain_mult = np.where(rain, 1.05, 1.0)
cal["store_open_flag"] = (hol_mult > 0).astype(int)

trend = 1 + 0.03 * (np.arange(D) / 365)              # ~3%/yr growth
price_mult = np.where(cal["date"] >= "2026-03-01", 1.04, 1.0)  # 4% menu price increase

# ------------------------------------------------------------------ promotions
promos = [
    ("P01", "Winter Large BYO 20% off", "2025-01-13", "2025-01-26", "I03", 20, 1.35, {"I02": .90, "I04": .90}),
    ("P02", "Calzone Week", "2025-04-07", "2025-04-20", "I06", 15, 1.40, {"I02": .95}),
    ("P03", "Summer Supreme Deal", "2025-07-14", "2025-07-27", "I05", 20, 1.40, {"I03": .92}),
    ("P04", "BBQ Chicken Fall Push", "2025-09-29", "2025-10-12", "I15", 20, 1.60, {"I13": .90}),
    ("P05", "Winter Large BYO 20% off", "2026-01-12", "2026-01-25", "I03", 20, 1.35, {"I02": .90, "I04": .90}),
    ("P06", "Calzone Week", "2026-04-06", "2026-04-19", "I06", 15, 1.40, {"I02": .95}),
    ("P07", "GF Specialty Launch 15% off", "2026-06-01", "2026-06-14", "I14", 15, 1.30, {"I09": .90}),
    ("P08", "Back-to-School Greek Salad", "2026-08-17", "2026-08-30", "I07", 15, 1.30, {}),
    ("P09", "Supreme October Deal", "2026-10-05", "2026-10-18", "I05", 20, 1.40, {"I03": .92}),
]
promo_df = pd.DataFrame([(p[0], p[1], p[2], p[3], p[4], p[5], "Discount campaign") for p in promos],
                        columns=["promo_id", "promo_name", "start_date", "end_date", "item_ids",
                                 "discount_pct", "promo_type"])
promo_df = pd.concat([promo_df, pd.DataFrame([
    ("P10", "Holiday Combo season (Nov-Dec)", "2024-12-01", "2024-12-31", "I11", 0, "Seasonal menu item"),
    ("P11", "Holiday Combo season (Nov-Dec)", "2025-11-01", "2025-12-31", "I11", 0, "Seasonal menu item"),
    ("P12", "Holiday Combo season (Nov-Dec)", "2026-11-01", "2026-11-30", "I11", 0, "Seasonal menu item"),
    ("P13", "Lunch Combo, Mon-Thu 11am-2pm", START, END, "I16", 0, "Standing daypart deal"),
    ("P00", "BOGO50 Large, every day, limit one per check", START, END, "I12", 0, "Standing value deal"),
], columns=promo_df.columns)], ignore_index=True)

item_mult = np.ones((D, I))
disc = np.zeros((D, I))
promo_id = np.full((D, I), "", dtype=object)
for pid, _, s, e, it, dpct, lift, cann in promos:
    win = (cal["date"] >= s) & (cal["date"] <= e)
    j = item_idx[it]
    item_mult[win, j] *= lift
    disc[win, j] = dpct
    promo_id[win, j] = pid
    for c, f in cann.items():
        item_mult[win, item_idx[c]] *= f
    post = (cal["date"] > e) & (cal["date"] <= pd.Timestamp(e) + pd.Timedelta(days=7))
    item_mult[post, j] *= 0.92                       # post-promo dip

# Seasonal Holiday Combo (on menu Nov 1 - Dec 31, builds toward mid-Dec)
on_menu = np.ones((D, I), bool)
j = item_idx["I11"]
mo, dy = cal["date"].dt.month, cal["date"].dt.day
hc_season = mo.isin([11, 12])
on_menu[:, j] = hc_season.to_numpy()
days_into = np.where(cal["date"].dt.month == 12, cal["date"].dt.day + 30, cal["date"].dt.day)
item_mult[:, j] *= np.clip(0.5 + 1.0 * days_into / 45, 0.5, 1.4)
for pid, s, e in [("P10", "2024-12-01", "2024-12-31"), ("P11", "2025-11-01", "2025-12-31"),
                  ("P12", "2026-11-01", "2026-11-30")]:
    promo_id[((cal["date"] >= s) & (cal["date"] <= e)).to_numpy(), j] = pid
promo_id[:, item_idx["I12"]] = "P00"

# Lunch Combo: Mon-Thu only, flat across those days, takes ~10% of Small BYO on those days
j16 = item_idx["I16"]
mon_thu = dow <= 3
on_menu[:, j16] = mon_thu
item_mult[:, j16] /= dow_mult[dow] / dow_mult.mean()
promo_id[mon_thu, j16] = "P13"
item_mult[mon_thu, item_idx["I01"]] *= 0.90

# New product launch: I14 from 2026-06-01 with 7-week ramp, cannibalizes I09
j14 = item_idx["I14"]
launch = pd.Timestamp("2026-06-01")
on_menu[:, j14] = cal["date"] >= launch
wk = ((cal["date"] - launch).dt.days / 7).to_numpy()
item_mult[:, j14] *= np.clip(0.30 + 0.10 * wk, 0.30, 1.0)
item_mult[(cal["date"] >= launch).to_numpy(), item_idx["I09"]] *= 0.85

# ------------------------------------------------------------------ true demand
day_level = dow_mult[dow] * m_arr * hol_mult * game_mult * rain_mult * trend          # (D,)
shock_dl = rng.gamma(25, 1 / 25, size=(D, L))                                     # store-day shock, CV 0.2
mu = (day_level[:, None, None] * loc_factor[None, :, None] * base_units[None, None, :]
      * item_mult[:, None, :] * shock_dl[:, :, None])
mu = mu * rng.gamma(12, 1 / 12, size=mu.shape)                                    # item noise
mu[~on_menu[:, None, :].repeat(L, 1)] = 0
true_demand = rng.poisson(mu)

# ------------------------------------------------------------------ inventory simulation (baseline ordering policy)
# Policy used "historically" (baseline to beat): order-up-to = 14-day avg usage x (lead + days to next order) x 1.10, rounded up to full cases.
lead = ingredients["lead_time_days"].to_numpy()
shelf = ingredients["shelf_life_days"].to_numpy()
case = ingredients["case_size"].to_numpy(float)
# Deliveries Monday and Thursday (given); 2-day lead time -> orders placed Sat (for Mon) and Tue (for Thu)
main_order_days = {5: 3, 1: 4}      # Sat order covers Mon-Wed (3 days), Tue order covers Thu-Sun (4 days)
spec_order_days = main_order_days   # GF crusts arrive on the same trucks

expected_daily = (base_units[None, :] * loc_factor[:, None]) @ bom             # (L, G) rough avg
lots = [[[] for _ in range(G)] for _ in range(L)]   # list of [qty, expiry_day_index]
for l in range(L):
    for g in range(G):
        lots[l][g].append([expected_daily[l, g] * (lead[g] + 4), shelf[g]])
pipeline = [dict() for _ in range(L)]               # arrival_day -> np.array(G)
usage_hist = np.zeros((D, L, G))

sold = np.zeros_like(true_demand)
inv_rows = []
for d in range(D):
    wd = dow[d]
    for l in range(L):
        # receive
        arr = pipeline[l].pop(d, None)
        received = np.zeros(G)
        if arr is not None:
            for g in range(G):
                if arr[g] > 0:
                    lots[l][g].append([arr[g], d + shelf[g]])
            received = arr
        on_hand_start = np.array([sum(q for q, _ in lots[l][g]) for g in range(G)])
        avail_after_receipt = on_hand_start
        # sell (capped by ingredient availability)
        dem = true_demand[d, l]
        need = dem @ bom
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(need > 0, np.minimum(1, avail_after_receipt / need), 1)
        frac = np.ones(I)
        for i in range(I):
            used_g = bom[i] > 0
            if used_g.any():
                frac[i] = ratio[used_g].min()
        s = np.floor(dem * frac + 1e-9).astype(int)
        sold[d, l] = s
        used = s @ bom
        usage_hist[d, l] = used
        # consume FIFO
        for g in range(G):
            rem = used[g]
            for lot in lots[l][g]:
                take = min(lot[0], rem)
                lot[0] -= take
                rem -= take
                if rem <= 1e-9:
                    break
            lots[l][g] = [lot for lot in lots[l][g] if lot[0] > 1e-9]
        # expire
        waste = np.zeros(G)
        for g in range(G):
            keep = []
            for lot in lots[l][g]:
                if lot[1] <= d + 1:      # expires before next day
                    waste[g] += lot[0]
                else:
                    keep.append(lot)
            lots[l][g] = keep
        on_hand_end = np.array([sum(q for q, _ in lots[l][g]) for g in range(G)])
        # order
        order = np.zeros(G)
        if d >= 27:
            avg7 = usage_hist[d - 13:d + 1, l].mean(0)
        else:
            avg7 = expected_daily[l]
        on_order = sum(pipeline[l].values()) if pipeline[l] else np.zeros(G)
        for g in range(G):
            sched = spec_order_days if ING[g] == "GF_CRUST" else main_order_days
            if wd in sched:
                cover = lead[g] + sched[wd]
                target = avg7[g] * cover * 1.10
                good_at_arrival = sum(q_ for q_, e_ in lots[l][g] if e_ > d + lead[g] + 1)
                q = max(0.0, target - good_at_arrival - (on_order[g] if np.ndim(on_order) else 0))
                order[g] = np.ceil(q / case[g]) * case[g] if q > 0 else 0
        if order.sum() > 0:
            for g in np.nonzero(order)[0]:
                a = d + lead[g]
                pipeline[l].setdefault(a, np.zeros(G))[g] += order[g]
        for g in range(G):
            inv_rows.append((d, l, g, on_hand_start[g] - received[g], received[g], used[g],
                             waste[g], on_hand_end[g], order[g]))

# ------------------------------------------------------------------ build output tables
inv = pd.DataFrame(inv_rows, columns=["d", "l", "g", "on_hand_start", "received", "used",
                                      "waste", "on_hand_end", "order_placed_qty"])
inv.insert(0, "date", dates[inv["d"]].strftime("%Y-%m-%d"))
inv.insert(1, "location_id", locations["location_id"].to_numpy()[inv["l"]])
inv.insert(2, "ingredient_id", np.array(ING)[inv["g"]])
inv = inv.drop(columns=["d", "l", "g"])
for c in ["on_hand_start", "received", "used", "waste", "on_hand_end", "order_placed_qty"]:
    inv[c] = inv[c].round(2)
inv["balance_check"] = (inv["on_hand_start"] + inv["received"] - inv["used"]
                        - inv["waste"] - inv["on_hand_end"]).round(2)

dd, ll, ii = np.meshgrid(np.arange(D), np.arange(L), np.arange(I), indexing="ij")
mask = on_menu[dd, ii] & (hol_mult[dd] > 0)
dd, ll, ii = dd[mask], ll[mask], ii[mask]
lp = menu["list_price"].to_numpy()[ii] * price_mult[dd]
dp = disc[dd, ii]
net_price = np.round(lp * (1 - dp / 100), 2)
units = sold[dd, ll, ii]
sales = pd.DataFrame({
    "date": dates[dd].strftime("%Y-%m-%d"),
    "location_id": locations["location_id"].to_numpy()[ll],
    "item_id": np.array(ITEMS)[ii],
    "units_sold": units.astype(float),
    "list_price": np.round(lp, 2),
    "discount_pct": dp,
    "net_price": net_price,
    "promo_id": promo_id[dd, ii],
    "stockout_flag": (units < true_demand[dd, ll, ii]).astype(int),
})
answer_key = sales[["date", "location_id", "item_id"]].copy()
answer_key["true_demand"] = true_demand[dd, ll, ii]
answer_key["units_sold"] = units
answer_key["lost_sales_units"] = answer_key["true_demand"] - answer_key["units_sold"]

# realistic messiness: ~0.7% missing units (POS sync gaps)
miss = rng.random(len(sales)) < 0.007
sales.loc[miss, "units_sold"] = np.nan
sales["net_sales"] = (sales["units_sold"] * sales["net_price"]).round(2)

# location-day orders & guests (Fri/Sat orders ~+62% vs Thu while sales ~+50%)
ld = sales.groupby(["date", "location_id"], as_index=False).agg(
    items_sold=("units_sold", "sum"), net_sales=("net_sales", "sum"))
ld_dow = pd.to_datetime(ld["date"]).dt.dayofweek.to_numpy()
IPO_WKDAY, IPO_FRISAT = 1.75, 1.45   # items per order (non-lunch); tuned so Fri orders ~ +62% vs Thu
lunch = sales[sales["item_id"] == "I16"].groupby(["date", "location_id"])["units_sold"].sum()
ld = ld.merge(lunch.rename("lunch_units").reset_index(), how="left").fillna({"lunch_units": 0})
ipo = np.where(np.isin(ld_dow, [4, 5]), IPO_FRISAT, IPO_WKDAY)
other = ld["items_sold"] - ld["lunch_units"]
ld["orders"] = np.round((ld["lunch_units"] + other / ipo) * rng.normal(1, .03, len(ld))).astype(int)
ld["guests"] = np.round(ld["orders"] * rng.normal(1.9, .08, len(ld))).astype(int)
ld["avg_check"] = (ld["net_sales"] / ld["orders"]).round(2)
ld = ld[["date", "location_id", "orders", "guests", "items_sold", "net_sales", "avg_check"]]

cal_out = cal.copy()
cal_out["date"] = cal_out["date"].dt.strftime("%Y-%m-%d")
cal_out = cal_out[["date", "day_of_week", "store_open_flag", "holiday_flag", "holiday_name",
                   "game_day_flag", "weather_temp_f", "rain_flag"]]
menu_out = menu.drop(columns=["_base_units"])
loc_out = locations.drop(columns=["size_factor"])

tables = {
    "locations": loc_out, "menu_items": menu_out, "ingredients": ingredients,
    "recipes_bom": bom_df, "promotions": promo_df, "calendar": cal_out,
    "sales_daily": sales, "location_daily": ld, "inventory_daily": inv,
    "answer_key_true_demand": answer_key,
}
for name, df in tables.items():
    df.to_csv(OUT / f"{name}.csv", index=False)
with pd.ExcelWriter(OUT / "copperleaf_pizza_demand_data.xlsx", engine="openpyxl") as xw:
    for name, df in tables.items():
        if name != "answer_key_true_demand":
            df.to_excel(xw, sheet_name=name[:31], index=False)
print("done")
