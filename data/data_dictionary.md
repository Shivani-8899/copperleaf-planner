# Copperleaf Pizza Co.: Synthetic Demand-Planning Dataset (Data Dictionary)

**Important:** Copperleaf Pizza Co. is a fictional company and all data is synthetic. No real company records were used or shared with any AI tool.
The data was generated from rough, rounded descriptions of patterns (busy days, seasonality, menu mix)
by `generate_data.py` with a fixed random seed (42), so it is fully reproducible.

- **Period:** 2024-12-01 to 2026-11-30 (2 years, daily)
- **Scope:** 8 locations · 16 menu items (the "SKUs") · 19 ingredients · 1 main distributor
- **Scale:** ~81k sales rows · ~5.8k location-days · ~111k inventory rows · ~$8.4M net sales

## How this maps to supply-chain planning

| Supply chain term | In this dataset |
|---|---|
| SKU | menu item (`item_id`) |
| Bill of materials | `recipes_bom` (item → ingredient quantities) |
| Components / raw materials | `ingredients` |
| Promotions / trade events | `promotions` (discount campaigns, seasonal Holiday Combo, Mon–Thu Lunch Combo, everyday BOGO) |
| New product introduction | I14 (12" GF Cauliflower Specialty) launched 2026-06-01 |
| Seasonal product | I11 (Medium Holiday Combo), on menu Nov 1 – Dec 31 only |
| Inventory / replenishment | `inventory_daily` (baseline ordering policy, FIFO, expiry) |
| Censored demand (lost sales) | `stockout_flag` in sales; true demand only in the answer key |

## Tables

### locations
| Column | Description |
|---|---|
| location_id | L01–L08 |
| location_name | Generic name (Location 1–8) |

### menu_items
| Column | Description |
|---|---|
| item_id | I01–I16 (I16 = Lunch Combo, Mon–Thu 11am–2pm) |
| item_name | Menu item name |
| category | Item group (Build Your Own Pizza, Specialty Pizza, Gluten-Free Pizza, etc.) |
| list_price | Base menu price in USD before the March 2026 price increase |
| launch_date | Launch date for new items (blank = on menu for the full period) |
| seasonal_window | Months the item is available, if seasonal |

### ingredients
| Column | Description |
|---|---|
| ingredient_id | Ingredient code |
| ingredient_name | Description |
| unit | each / lb |
| unit_cost | USD per unit |
| supplier | Main Distributor (all ingredients, including frozen GF crusts) |
| lead_time_days | Days from order to delivery |
| shelf_life_days | Days usable after receipt |
| case_size | Minimum order multiple |

### recipes_bom
| Column | Description |
|---|---|
| item_id | Menu item |
| ingredient_id | Ingredient used |
| qty_per_item | Quantity of the ingredient per item sold |
| unit | Unit of the quantity |

### promotions
| Column | Description |
|---|---|
| promo_id | P00–P13 |
| promo_name | Campaign name |
| start_date, end_date | Active window (inclusive) |
| item_ids | Promoted item |
| discount_pct | Discount off the list price (0 for seasonal or standing deals) |
| promo_type | Discount campaign / Seasonal menu item / Standing value deal |

### calendar
| Column | Description |
|---|---|
| date | Calendar day |
| day_of_week | Day name |
| store_open_flag | 0 on Christmas Day (all stores closed) |
| holiday_flag, holiday_name | Holidays and big events (Super Bowl, Thanksgiving, Halloween, etc.) |
| game_day_flag | College football home game Saturday (approximate, not a real schedule) |
| weather_temp_f, rain_flag | Synthetic Birmingham-like weather |

### sales_daily (one row per date × location × item on the menu)
| Column | Description |
|---|---|
| date, location_id, item_id | Keys |
| units_sold | Units sold. About 0.7% are blank to simulate POS sync gaps |
| list_price | Menu price that day (4% increase from 2026-03-01) |
| discount_pct | Promo discount applied |
| net_price | list_price × (1 − discount) |
| net_sales | units_sold × net_price |
| promo_id | Promotion active for this item that day, if any |
| stockout_flag | 1 = demand was higher than sales because an ingredient ran out |

### location_daily (one row per date × location)
| Column | Description |
|---|---|
| orders | Number of tickets |
| guests | Number of guests |
| items_sold | Total units sold |
| net_sales | Total net sales |
| avg_check | net_sales ÷ orders |

### inventory_daily (one row per date × location × ingredient)
| Column | Description |
|---|---|
| on_hand_start | Stock at open, before the day's delivery |
| received | Delivery received that morning |
| used | Consumed by sales (units sold × BOM) |
| waste | Stock that expired and was discarded |
| on_hand_end | Stock at close |
| order_placed_qty | Quantity ordered that day (arrives after the lead time) |
| balance_check | start + received − used − waste − end (should be 0, ±0.01 from rounding) |

### answer_key_true_demand.csv (CSV only, kept out of the Excel workbook on purpose)
True underlying demand before stockouts (`true_demand`, `units_sold`, `lost_sales_units`).
In real life you never see this. Use it only to **validate** forecasts and to measure lost sales.
Don't use it to train models.

## Built-in patterns (assumptions)

| Pattern | Setting | Source |
|---|---|---|
| Busiest days | Fri and Sat. Fri sales about +50% vs Thu; orders/guests about +62–65% (smaller average check) | Your input |
| Busiest months | December first (about 1.22× the monthly average), March second (about 1.15×), then October, January and February (about 1.06–1.09×) | Your input |
| Slowest months | July (about 0.81×), August (0.86×), September (0.89×) | Your input |
| Other weekdays | Mon lowest; Sun a little below Thu | Assumed |
| Other months | April to June and November near average | Assumed |
| Item volumes | Average units per location per day as listed by you (e.g., BYO sizes about 10, Supreme about 8) | Your input |
| Holidays | Super Bowl +60%, Thanksgiving −65%, Christmas closed, NYE +30%, Halloween +25%, etc. | Assumed |
| Game days | About 7 home Saturdays per season +20%; rivalry game +35% | Assumed |
| Standing deals | Holiday Combo Nov–Dec; Lunch Combo Mon–Thu 11am–2pm (about 8 per location per day, takes about 10% of Small BYO those days); BOGO50 Large every day, limit one per check | Your input (volumes assumed) |
| Discount campaigns | 9 two-week campaigns, 15–20% off, cannibalization of similar items, 8% dip the week after | Assumed |
| New product | I14 launches 2026-06-01, ramps from 30% to 100% over about 7 weeks, takes about 15% of I09's sales | Assumed |
| Growth | About 3% per year | Assumed |
| Pricing | 4% menu price increase on 2026-03-01 | Assumed |
| Supply | Deliveries Monday and Thursday (your input); 2-day lead time, so orders are placed Saturday and Tuesday (assumed) | Your input + assumed |
| Baseline ordering policy | Order up to 14-day average usage × (lead time + days to the next order) × 1.10, rounded up to full cases | Assumed: the "current process" to beat |

## What the baseline produces (pain points to solve)

- **Stockouts:** About 2.2% of item-days and about 1.3% of demand lost. They pile up on Sundays (12.5%), after the weekend rush and before Monday's truck, and are also higher on game days (4.2%), during discount campaigns (5.4%), for the Holiday Combo (5.9%) and for the new launch (4.2%).
- **Waste:** About 3.1% of ingredient spend overall. It's concentrated in slow-moving perishables bought in full cases: chicken about 33%, tomato about 28%, lettuce about 15%.
- **Messy data:** About 0.7% of `units_sold` values are missing.

These are the problems a better forecast and ordering plan should reduce.
