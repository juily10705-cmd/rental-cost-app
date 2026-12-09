# ==========================================
# rental_engine.py - 地圖通勤、多目的地加權與電費試算引擎
# ==========================================
import math
import requests
import re
import streamlit as st
from rental_config import DEFAULT_CONSTANTS, TAIPOWER_TIERS


def get_constants(data_or_constants: dict | None) -> dict:
    merged = dict(DEFAULT_CONSTANTS)
    if isinstance(data_or_constants, dict):
        src = data_or_constants.get("constants", data_or_constants)
        if isinstance(src, dict):
            for k, v in src.items():
                if k in merged and isinstance(v, (int, float)):
                    merged[k] = v
    return merged


def estimate_ac_monthly_kwh(daily_hours: float, watts: float, days_per_month: int = 28) -> int:
    """依每日冷氣時數、冷氣瓦數 (W) 與每月使用天數估算冷氣耗電度數 (kWh)"""
    return round((max(0.0, daily_hours) * max(0.0, watts) / 1000.0) * max(1, days_per_month))


def fetch_map_route_info(origin: str, destination: str, api_key: str) -> dict:
    if not origin.strip() or not destination.strip():
        return {"ok": False, "error": "請先填寫起點與終點地址"}

    if api_key and api_key.strip():
        try:
            url = "https://maps.googleapis.com/maps/api/directions/json"
            params = {
                "origin": origin,
                "destination": destination,
                "mode": "driving",
                "language": "zh-TW",
                "key": api_key.strip(),
            }
            resp = requests.get(url, params=params, timeout=8).json()
            if resp.get("status") == "OK":
                leg = resp["routes"][0]["legs"][0]
                dist_km = round(leg["distance"]["value"] / 1000.0, 2)
                duration_txt = leg["duration"]["text"]
                return {
                    "ok": True,
                    "source": "Google Maps Directions API",
                    "distance_km": dist_km,
                    "duration_text": duration_txt,
                }
        except Exception:
            pass

    try:
        headers = {"User-Agent": "TaiwanRentalCostCalculator/1.0"}
        r1 = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": origin, "format": "json", "limit": 1, "countrycodes": "tw"},
            headers=headers,
            timeout=6,
        ).json()
        r2 = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": destination, "format": "json", "limit": 1, "countrycodes": "tw"},
            headers=headers,
            timeout=6,
        ).json()

        if r1 and r2:
            lat1, lon1 = math.radians(float(r1[0]["lat"])), math.radians(float(r1[0]["lon"]))
            lat2, lon2 = math.radians(float(r2[0]["lat"])), math.radians(float(r2[0]["lon"]))
            dlat = lat2 - lat1
            dlon = lon2 - lon1
            a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
            straight_km = 2 * 6371 * math.asin(math.sqrt(a))
            road_km = round(max(0.8, straight_km * 1.32), 2)
            return {
                "ok": True,
                "source": "地圖座標路徑估算 (1.32x 道路係數)",
                "distance_km": road_km,
                "duration_text": f"約 {max(5, round(road_km * 2.5))} 分鐘",
            }
        return {"ok": False, "error": "地圖無法定位其中一個地址，請確認路名/門牌或手動輸入單程公里數。"}
    except Exception as e:
        return {"ok": False, "error": f"地圖連線逾時 ({e})，請直接手動輸入單程公里數。"}


def estimate_single_mode_monthly_cost(
    mode: str,
    one_way_km: float,
    work_days: int,
    is_sub_mode: bool = False,
    consts: dict | None = None,
) -> tuple[int, str]:
    c = get_constants(consts)
    scooter_kpl = float(c["SCOOTER_KM_PER_L"])
    car_kpl = float(c["CAR_KM_PER_L"])
    fuel_price = float(c["FUEL_PRICE_PER_L"])
    tpass_rate = int(c["TPASS_MONTHLY_RATE"])

    factor = 0.30 if is_sub_mode else 1.0
    effective_one_way = one_way_km * factor
    monthly_km = (one_way_km * 2) * work_days * factor

    if mode == "捷運月票(TPASS)":
        return tpass_rate, f"捷運月票固定 ${tpass_rate:,}/月"
    elif mode == "機車":
        liters = round(monthly_km / max(1.0, scooter_kpl))
        cost = round(liters * fuel_price)
        return cost, f"機車 {round(monthly_km, 1)}km/月 ÷ {scooter_kpl:g}km/L = {liters}L × {fuel_price:g}元 = ${cost:,}"
    elif mode == "汽車":
        liters = round(monthly_km / max(1.0, car_kpl))
        cost = round(liters * fuel_price)
        return cost, f"汽車 {round(monthly_km, 1)}km/月 ÷ {car_kpl:g}km/L = {liters}L × {fuel_price:g}元 = ${cost:,}"
    elif mode == "捷運":
        if effective_one_way <= 5:
            fare = 20
        elif effective_one_way <= 8:
            fare = 25
        elif effective_one_way <= 11:
            fare = 30
        elif effective_one_way <= 15:
            fare = 35
        else:
            fare = 45
        cost = fare * 2 * work_days
        return cost, f"捷運單程約{fare}元×2趟×{work_days}天 = ${cost:,}"
    elif mode == "公車":
        segments = 1 if effective_one_way <= 8 else 2
        fare = 15 * segments
        cost = fare * 2 * work_days
        return cost, f"公車{segments}段票({fare}元)×2趟×{work_days}天 = ${cost:,}"
    elif mode in ["步行/腳踏車", "無"]:
        return 0, f"{mode} ($0)"
    else:
        cost = round(monthly_km * 1.5)
        return cost, f"自訂({mode}) 依距離估算 ${cost:,}"


def calculate_extra_destinations_cost(
    extra_destinations: list[dict] | None,
    has_tpass: bool,
    consts: dict | None = None,
) -> tuple[int, list[str]]:
    """依每週造訪頻率加權計算額外常去地點（健身房、補習班、伴侶住處等）的月通勤費"""
    if not extra_destinations:
        return 0, []
    c = get_constants(consts)
    weeks_per_month = float(c["WEEKS_PER_MONTH"])
    tpass_rate = int(c["TPASS_MONTHLY_RATE"])

    total_extra = 0
    notes = []
    for item in extra_destinations:
        label = (item.get("label") or "其他地點").strip()
        mode = item.get("mode", "機車")
        one_way_km = float(item.get("oneWayKm", 0.0))
        weekly_visits = float(item.get("weeklyVisits", 0.0))
        if weekly_visits <= 0:
            continue
        monthly_visits = max(1, round(weekly_visits * weeks_per_month))
        if has_tpass and mode in ["捷運", "公車", "捷運月票(TPASS)", "步行/腳踏車"]:
            cost = 0
            note = f"{label}(每週{weekly_visits:g}次，TPASS已涵蓋 $0)"
        elif mode == "捷運月票(TPASS)":
            cost = tpass_rate
            note = f"{label}(月票 ${tpass_rate:,})"
        else:
            cost, _ = estimate_single_mode_monthly_cost(mode, one_way_km, monthly_visits, is_sub_mode=False, consts=c)
            note = f"{label}({mode}，每週{weekly_visits:g}次≈{monthly_visits}趟/月 ${cost:,})"
        total_extra += cost
        notes.append(note)
    return total_extra, notes


def calculate_combined_commute(
    main_mode: str,
    sub_mode: str,
    one_way_km: float,
    work_days: int,
    extra_destinations: list[dict] | None = None,
    consts: dict | None = None,
) -> tuple[int, str]:
    c = get_constants(consts)
    tpass_rate = int(c["TPASS_MONTHLY_RATE"])
    has_tpass = (main_mode == "捷運月票(TPASS)" or sub_mode == "捷運月票(TPASS)")

    if has_tpass:
        other = sub_mode if main_mode == "捷運月票(TPASS)" else main_mode
        if other in ["無", "捷運", "公車", "步行/腳踏車", "捷運月票(TPASS)"]:
            base_cost = tpass_rate
            base_note = f"捷運月票(TPASS) 固定 ${tpass_rate:,}/月"
        else:
            other_cost, other_note = estimate_single_mode_monthly_cost(other, one_way_km, work_days, is_sub_mode=True, consts=c)
            base_cost = tpass_rate + other_cost
            base_note = f"TPASS ${tpass_rate:,} + {other_note}"
    else:
        main_cost, main_note = estimate_single_mode_monthly_cost(main_mode, one_way_km, work_days, is_sub_mode=False, consts=c)
        sub_cost, sub_note = estimate_single_mode_monthly_cost(sub_mode, one_way_km, work_days, is_sub_mode=True, consts=c)
        if {main_mode, sub_mode} == {"公車", "捷運"}:
            discount = 8 * 2 * work_days
            base_cost = max(0, main_cost + sub_cost - discount)
            base_note = f"{main_note} + {sub_note} - 轉乘優惠${discount} = ${base_cost:,}"
        else:
            base_cost = main_cost + sub_cost
            base_note = main_note if sub_mode == "無" else f"{main_note} + {sub_note}"

    extra_cost, extra_notes = calculate_extra_destinations_cost(extra_destinations, has_tpass=has_tpass, consts=c)
    total = base_cost + extra_cost
    if extra_notes:
        full_note = f"{base_note} + 多目的地加權(${extra_cost:,}：{'；'.join(extra_notes)}) = ${total:,}"
    else:
        full_note = base_note
    return total, full_note


def get_taipower_tier_breakdown(kwh: float, is_summer: bool) -> list[dict]:
    """拆解台電各級距耗電度數與金額明細"""
    remaining = max(0.0, float(kwh))
    prev_limit = 0.0
    rows = []
    for idx, (limit, s_rate, ns_rate) in enumerate(TAIPOWER_TIERS, start=1):
        if remaining <= 0:
            break
        span = float("inf") if limit == float("inf") else (limit - prev_limit)
        used = remaining if span == float("inf") else min(remaining, span)
        rate = s_rate if is_summer else ns_rate
        subtotal = round(used * rate)
        tier_range = f"{int(prev_limit)+1}~{int(limit)}度" if limit != float("inf") else f"{int(prev_limit)+1}度以上"
        rows.append(
            {
                "級距": f"第{idx}段 ({tier_range})",
                "使用度數 (度)": round(used, 1),
                "單價 (元/度)": rate,
                "級距小計 (元)": subtotal,
            }
        )
        remaining -= used
        if limit != float("inf"):
            prev_limit = limit
    return rows


def calc_taipower_tiered_bill(kwh: float, is_summer: bool) -> float:
    return sum(r["級距小計 (元)"] for r in get_taipower_tier_breakdown(kwh, is_summer))


def calculate_property_costs(prop: dict, habits: dict, start_month: int, duration_months: int, consts: dict | None = None) -> dict:
    c = get_constants(consts)
    top_mult = float(c["TOP_FLOOR_MULTIPLIER"])

    total_rent = 0
    total_mgmt_fixed = 0
    total_mgmt_water_net = 0
    total_parking = 0
    total_elec = 0
    total_commute = 0
    total_net_commute = 0
    monthly_records = []

    prop_id = prop["id"]
    specific = habits.get("propertySpecific", {}).get(prop_id, {})
    monthly_commute = specific.get("monthlyCommuteCost", 0)
    global_h = habits["globalHabits"]
    amenities = prop.get("includedAmenities", {})
    elec_rule = prop.get("electricityRule", {})
    shared_elec_fee = int(elec_rule.get("sharedMonthlyFee", 0) or 0)

    for i in range(duration_months):
        curr_month = ((start_month - 1 + i) % 12) + 1
        is_summer = 6 <= curr_month <= 9

        m_rent = prop["explicitCosts"]["monthlyRent"]
        m_water = 0 if amenities.get("hasWater", False) else prop["explicitCosts"]["waterFee"]
        m_parking = prop["explicitCosts"]["parkingFee"]
        m_mgmt_fixed = (
            prop["explicitCosts"]["managementFee"]
            + m_water
            + prop["explicitCosts"]["internetFee"]
            + m_parking
        )

        if amenities.get("hasElectricity", False) or elec_rule.get("type") == "INCLUDED":
            m_elec = 0
        else:
            kwh = global_h["summerMonthlyKwh"] if is_summer else global_h["nonSummerMonthlyKwh"]
            if amenities.get("isTopFloorAdd", False):
                kwh = round(kwh * top_mult)

            e_type = elec_rule.get("type", "FIXED_FLAT")
            if e_type == "TAIPOWER":
                m_elec = calc_taipower_tiered_bill(kwh, is_summer)
            elif e_type == "AC_ONLY":
                ac_ratio = elec_rule.get("acOnlyRatio", 0.65) if is_summer else 0.20
                ac_kwh = round(kwh * ac_ratio)
                m_elec = round(ac_kwh * elec_rule.get("summerRate", 5.0))
            else:
                rate = elec_rule.get("summerRate", 5.0) if is_summer else elec_rule.get("nonSummerRate", 5.0)
                m_elec = round(kwh * rate)

            # 加上分租套房常見「公共電費分攤」
            m_elec += shared_elec_fee

        m_extra_net = 0 if amenities.get("hasInternet", False) else global_h["neededInternetCost"]
        m_mgmt_water_net = (
            prop["explicitCosts"]["managementFee"]
            + m_water
            + prop["explicitCosts"]["internetFee"]
            + m_extra_net
        )
        m_misc = global_h.get("monthlyMiscCost", 0)
        m_commute = monthly_commute + m_misc
        m_net_commute = m_extra_net + m_commute

        total_rent += m_rent
        total_mgmt_fixed += m_mgmt_fixed
        total_mgmt_water_net += m_mgmt_water_net
        total_parking += m_parking
        total_elec += m_elec
        total_commute += m_commute
        total_net_commute += m_net_commute

        monthly_records.append(
            {
                "月份": f"{curr_month}月({'夏' if is_summer else '非夏'})",
                "純租金": m_rent,
                "管理費/水費/網路費": m_mgmt_water_net,
                "車位費": m_parking,
                "預估電費": m_elec,
                "通勤費": m_commute,
                "當月總計": m_rent + m_mgmt_water_net + m_parking + m_elec + m_commute,
            }
        )

    total_explicit = total_rent + total_mgmt_fixed
    total_implicit = total_elec + total_net_commute
    grand_total = total_rent + total_mgmt_water_net + total_parking + total_elec + total_commute
    upfront_cash = (
        prop["explicitCosts"]["monthlyRent"] * prop.get("depositMonths", 2)
        + prop["explicitCosts"]["monthlyRent"]
        + prop.get("agentFee", 0)
    )

    return {
        "id": prop_id,
        "name": prop["name"],
        "total_rent": total_rent,
        "total_mgmt_fixed": total_mgmt_fixed,
        "total_mgmt_water_net": total_mgmt_water_net,
        "total_parking": total_parking,
        "total_explicit": total_explicit,
        "total_elec": total_elec,
        "total_commute": total_commute,
        "total_net_commute": total_net_commute,
        "total_implicit": total_implicit,
        "grand_total": grand_total,
        "monthly_avg": round(grand_total / duration_months),
        "implicit_ratio": round((total_implicit / grand_total * 100), 1) if grand_total > 0 else 0,
        "upfront_cash": upfront_cash,
        "monthly_records": monthly_records,
    }
@st.cache_data(show_spinner=False, ttl=3600)


def _clean_tw_addr_candidates(address: str) -> list[str]:
    raw = (address or "").strip().replace("臺北市", "台北市")
    if not raw:
        return []
    candidates = [raw]

    # 1. 移除「XX里」
    no_li = re.sub(r"[^\s]{1,6}里", "", raw).strip()
    if no_li and no_li not in candidates:
        candidates.append(no_li)

    # 2. 移除「XX號」及之後的樓層/巷弄細節，保留到「路/街/段/巷/弄」
    no_num = re.sub(r"\d+號.*$", "", no_li).strip()
    if no_num and no_num not in candidates:
        candidates.append(no_num)

    # 3. 若還是查不到，抓出「縣市 + 區 + 主要路/街/大道/段」
    m = re.match(r"^(.{2,3}[市縣].{1,4}[區鄉鎮市].*?(?:大道|路|街|段))", no_num)
    if m:
        road_only = m.group(1).strip()
        if road_only not in candidates:
            candidates.append(road_only)

    return candidates


@st.cache_data(show_spinner=False, ttl=3600)
def geocode_tw_address(address: str):
    addr = (address or "").strip()
    if not addr:
        return None, "地址不可為空"

    url = "https://nominatim.openstreetmap.org/search"
    headers = {"User-Agent": "RentalCostApp/6.0 (local-personal-tool)"}
    last_err = f"找不到地址座標：{addr}"

    for cand in _clean_tw_addr_candidates(addr):
        params = {
            "q": cand,
            "format": "json",
            "limit": 1,
            "countrycodes": "tw",
        }
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=8)
            resp.raise_for_status()
            results = resp.json()
            if results:
                return (float(results[0]["lat"]), float(results[0]["lon"])), None
        except requests.RequestException as e:
            last_err = f"地理編碼查詢失敗：{e}"

    return None, f"{last_err}（建議改用附近捷運站或路口/路段名稱）"


@st.cache_data(show_spinner=False, ttl=3600)
def fetch_osrm_route_km(origin_addr: str, dest_addr: str, mode: str = "機車"):
    orig_pt, err1 = geocode_tw_address(origin_addr)
    if err1:
        return None, f"起點{err1}"

    dest_pt, err2 = geocode_tw_address(dest_addr)
    if err2:
        return None, f"終點{err2}"

    if mode in ("汽車", "機車"):
        profile = "driving"
    elif mode in ("步行/腳踏車", "腳踏車", "YouBike"):
        profile = "cycling"
    else:
        profile = "driving"

    lat1, lon1 = orig_pt
    lat2, lon2 = dest_pt
    osrm_url = f"https://router.project-osrm.org/route/v1/{profile}/{lon1},{lat1};{lon2},{lat2}"
    params = {"overview": "false"}

    try:
        resp = requests.get(osrm_url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        routes = data.get("routes", [])
        if data.get("code") != "Ok" or not routes:
            return None, "OSRM 查無可行路網路線"
        dist_meters = routes[0].get("distance")
        if dist_meters is None:
            return None, "OSRM 回傳缺少距離欄位"
        return round(float(dist_meters) / 1000.0, 2), None
    except requests.RequestException as e:
        return None, f"OSRM 路線查詢失敗：{e}"