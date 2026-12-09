import json
import os
import re
from datetime import datetime
import pandas as pd
import streamlit as st
import plotly.graph_objects as go

from rental_config import (
    DATA_FILE,
    DEFAULT_CONSTANTS,
    DEFAULT_DATA,
    LIFE_TAG_OPTIONS,
    MAIN_MODES,
    SUB_MODES,
    EXTRA_DEST_MODES,
)
from rental_parser import parse_rental_text
from rental_engine import (
    fetch_osrm_route_km,
    get_constants,
    estimate_ac_monthly_kwh,
    fetch_map_route_info,
    calculate_combined_commute,
    get_taipower_tier_breakdown,
    calculate_property_costs,
)
from rental_reports import generate_comparison_pdf

# ==========================================
# 1. 系統設定與本地 JSON 資料持久化
# ==========================================
st.set_page_config(page_title="台灣租屋真實成本試算與比較工具", page_icon="🏠", layout="wide")


def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                loaded.setdefault("googleMapsApiKey", "")
                loaded.setdefault("constants", dict(DEFAULT_CONSTANTS))
                for k, v in DEFAULT_CONSTANTS.items():
                    loaded["constants"].setdefault(k, v)
                loaded.setdefault("habits", {}).setdefault("globalHabits", {})
                gh = loaded["habits"]["globalHabits"]
                gh.setdefault("summerMonthlyKwh", 450)
                gh.setdefault("nonSummerMonthlyKwh", 200)
                gh.setdefault("acDailyHoursSummer", 8.0)
                gh.setdefault("acDailyHoursNonSummer", 2.0)
                gh.setdefault("acWatts", 1200)
                gh.setdefault("acDaysPerMonth", 28)
                gh.setdefault("neededInternetCost", 500)
                gh.setdefault("monthlyMiscCost", 0)
                gh.setdefault("workDaysPerMonth", 22)
                loaded["habits"].setdefault("propertySpecific", {})
                for p in loaded.get("properties", []):
                    p.setdefault("address", "")
                    p.setdefault("listingUrl", "")
                    p.setdefault("lifeTags", [])
                    p.setdefault("includedAmenities", {})
                    p["includedAmenities"].setdefault("hasInternet", True)
                    p["includedAmenities"].setdefault("hasWater", p.get("explicitCosts", {}).get("waterFee", 0) == 0)
                    p["includedAmenities"].setdefault("hasElectricity", p.get("electricityRule", {}).get("type") == "INCLUDED")
                    p["includedAmenities"].setdefault("isTopFloorAdd", False)
                    p.setdefault("electricityRule", {})
                    p["electricityRule"].setdefault("acOnlyRatio", 0.65)
                    p["electricityRule"].setdefault("sharedMonthlyFee", 0)
                return loaded
        except Exception:
            pass
    save_data(DEFAULT_DATA)
    return json.loads(json.dumps(DEFAULT_DATA))


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ==========================================
# 2. Streamlit 互動介面 (三頁式工作流)
# ==========================================
data = load_data()
consts = get_constants(data)

st.title("🏠 台灣租屋真實成本試算與比較工具")
st.caption("模組化架構｜支援全文智慧解析、多目的地加權通勤、冷氣時數與公共電費分攤、台電級距拆解與報表匯出")

tab1, tab2, tab3 = st.tabs([
    "1️⃣ 物件建檔與智慧解析",
    "2️⃣ 用電習慣、多地通勤與常數設定",
    "3️⃣ 多物件總成本比較與匯出",
])

# ------------------------------------------
# TAB 1: 物件建檔與智慧解析
# ------------------------------------------
with tab1:
    col_left, col_right = st.columns([1.1, 1.2], gap="large")

    with col_left:
        st.subheader("📋 步驟 A：貼上租屋網頁全文")
        raw_input = st.text_area(
            "請在 591、好房網或臉書社團按 Ctrl+A 全選並貼上（亦可直接貼上房東訊息）：",
            height=200,
            placeholder='''例如：\n中山區捷運旁獨立套房\n
            地址：台北市中山區南京東路二段100號\n
            租金：16,500元/月\n
            押金：二個月\n
            管理費：1,000元/月\n
            電費：夏月6元，非夏月5元...''',
        )
        if st.button("✨ 自動解析填入右側表單", type="primary", use_container_width=True):
            if raw_input.strip():
                st.session_state["parsed_draft"] = parse_rental_text(raw_input)
                st.success("解析完成！已自動萃取租金、地址、水電規則與生活圈標籤，請在右側確認。")
            else:
                st.warning("請先貼上租屋資訊文字。")

        st.divider()
        st.subheader("🗂️ 已儲存的租屋清單（可直接展開編輯）")
        if not data["properties"]:
            st.info("目前尚無儲存的房屋。")
        else:
            for p in data["properties"]:
                pid = p["id"]
                am = p.get("includedAmenities", {})
                er = p.get("electricityRule", {})
                ec = p.get("explicitCosts", {})
                saved_url = p.get("listingUrl", "").strip()
                saved_tags = p.get("lifeTags", [])
                shared_fee_saved = int(er.get("sharedMonthlyFee", 0) or 0)

                with st.expander(f"🏠 {p['name']} ｜ 月租 ${ec.get('monthlyRent', 0):,}"):
                    if am.get("hasElectricity") or er.get("type") == "INCLUDED":
                        elec_desc = "✅ 租金已含電費 (自動歸零)"
                    elif er.get("type") == "AC_ONLY":
                        elec_desc = f"❄️ 僅冷氣另計 ({er.get('summerRate', 5.0)} 元/度)"
                    elif er.get("type") == "TAIPOWER":
                        elec_desc = "⚡ 依台電帳單累進計費"
                    else:
                        elec_desc = f"⚡ 夏月 {er.get('summerRate', 5.0)} 元 / 非夏月 {er.get('nonSummerRate', 5.0)} 元"
                    if not (am.get("hasElectricity") or er.get("type") == "INCLUDED") and shared_fee_saved > 0:
                        elec_desc += f" ＋ 公共電費分攤 ${shared_fee_saved:,}/月"

                    water_desc = "包水 ($0)" if am.get("hasWater") else f"水費 ${ec.get('waterFee', 0):,}"
                    net_desc = "含網路 ($0)" if am.get("hasInternet") else "未附網路"

                    st.write(f"- **租屋處地址**：{p.get('address') or '未填寫'}")
                    if saved_url:
                        st.markdown(f"- **租屋網連結**：[{saved_url}]({saved_url})")
                    else:
                        st.write("- **租屋網連結**：尚未填寫")
                    st.write(f"- **周圍生活圈**：{'、'.join(saved_tags) if saved_tags else '尚未標註'}")
                    st.write(
                        f"- **固定月費**：租金 ${ec.get('monthlyRent', 0):,} + 管理費 ${ec.get('managementFee', 0):,} + {water_desc} + 車位 ${ec.get('parkingFee', 0):,}"
                    )
                    st.write(f"- **電費規則**：{elec_desc}")
                    st.write(
                        f"- **其他條件**：{net_desc} ｜ {'頂樓加蓋 (+15%耗電)' if am.get('isTopFloorAdd') else '一般樓層'}"
                    )

                    edit_mode_key = f"editing_prop_{pid}"
                    is_editing = st.session_state.get(edit_mode_key, False)

                    act_c1, act_c2 = st.columns(2)
                    with act_c1:
                        if st.button(
                            "❌ 取消編輯" if is_editing else "✏️ 編輯此物件",
                            key=f"toggle_edit_{pid}",
                            use_container_width=True,
                        ):
                            st.session_state[edit_mode_key] = not is_editing
                            st.rerun()
                    with act_c2:
                        if st.button("🗑️ 刪除此物件", key=f"del_{pid}", use_container_width=True):
                            data["properties"] = [item for item in data["properties"] if item["id"] != pid]
                            data["habits"]["propertySpecific"].pop(pid, None)
                            st.session_state.pop(edit_mode_key, None)
                            save_data(data)
                            st.rerun()

                    if is_editing:
                        st.markdown("---")
                        st.markdown("**✏️ 編輯房屋資訊、連結、周圍生活圈與公共電費分攤**")
                        e_name = st.text_input("物件名稱 *", value=p.get("name", ""), key=f"ed_name_{pid}")
                        e_addr = st.text_input("租屋處地址", value=p.get("address", ""), key=f"ed_addr_{pid}")
                        e_url = st.text_input(
                            "租屋網連結 (URL)",
                            value=saved_url,
                            placeholder="https://rent.591.com.tw/...",
                            key=f"ed_url_{pid}",
                        )

                        preset_selected = [t for t in saved_tags if t in LIFE_TAG_OPTIONS]
                        custom_existing = [t for t in saved_tags if t not in LIFE_TAG_OPTIONS]
                        e_tags = st.multiselect(
                            "周圍生活圈標籤（可複選）",
                            options=LIFE_TAG_OPTIONS,
                            default=preset_selected,
                            key=f"ed_tags_{pid}",
                        )
                        e_custom_tags = st.text_input(
                            "自訂補充生活圈標籤（多個請用頓號或逗號分隔）",
                            value="、".join(custom_existing),
                            placeholder="例如：近夜市、有Ubike、警衛管理",
                            key=f"ed_ctags_{pid}",
                        )

                        e_inc1, e_inc2, e_inc3, e_inc4 = st.columns(4)
                        with e_inc1:
                            e_has_elec = st.checkbox(
                                "含電費",
                                value=bool(am.get("hasElectricity", False) or er.get("type") == "INCLUDED"),
                                key=f"ed_helec_{pid}",
                            )
                        with e_inc2:
                            e_has_water = st.checkbox("含水費", value=bool(am.get("hasWater", True)), key=f"ed_hwater_{pid}")
                        with e_inc3:
                            e_has_net = st.checkbox("含網路", value=bool(am.get("hasInternet", True)), key=f"ed_hnet_{pid}")
                        with e_inc4:
                            e_is_top = st.checkbox("頂加", value=bool(am.get("isTopFloorAdd", False)), key=f"ed_top_{pid}")

                        ef1, ef2 = st.columns(2)
                        with ef1:
                            e_rent = st.number_input("月租金 (元)", min_value=0, step=500, value=int(ec.get("monthlyRent", 0)), key=f"ed_rent_{pid}")
                            e_water = st.number_input(
                                "固定水費 (元/月)",
                                min_value=0,
                                step=50,
                                value=0 if e_has_water else (int(ec.get("waterFee") or 0) or 100),
                                disabled=e_has_water,
                                key=f"ed_water_{pid}",
                            )
                            e_park = st.number_input("車位費 (元/月)", min_value=0, step=100, value=int(ec.get("parkingFee", 0)), key=f"ed_park_{pid}")
                        with ef2:
                            e_mgmt = st.number_input("管理費 (元/月)", min_value=0, step=100, value=int(ec.get("managementFee", 0)), key=f"ed_mgmt_{pid}")
                            e_fnet = st.number_input(
                                "房東收網路費 (元/月)",
                                min_value=0,
                                step=50,
                                value=0 if e_has_net else int(ec.get("internetFee", 0)),
                                disabled=e_has_net,
                                key=f"ed_fnet_{pid}",
                            )
                            e_dep = st.number_input("押金月數", min_value=0, max_value=6, value=int(p.get("depositMonths", 2)), key=f"ed_dep_{pid}")

                        if e_has_elec:
                            e_etype = "INCLUDED"
                            e_srate = 0.0
                            e_nsrate = 0.0
                            e_ac_ratio = float(er.get("acOnlyRatio", 0.65))
                            e_shared_fee = 0
                        else:
                            e_opts = ["FIXED_FLAT", "FIXED_SEASONAL", "TAIPOWER", "AC_ONLY"]
                            e_lbls = {
                                "FIXED_FLAT": "全年單一度數費率",
                                "FIXED_SEASONAL": "夏月 / 非夏月不同費率",
                                "TAIPOWER": "依台電帳單累進計費",
                                "AC_ONLY": "僅冷氣電費另計",
                            }
                            cur_et = er.get("type", "FIXED_FLAT")
                            e_idx = e_opts.index(cur_et) if cur_et in e_opts else 0
                            e_etype = st.selectbox("電費計價方式", options=e_opts, format_func=lambda x: e_lbls[x], index=e_idx, key=f"ed_etype_{pid}")
                            e_ac_ratio = float(er.get("acOnlyRatio", 0.65))
                            if e_etype == "TAIPOWER":
                                e_srate = 0.0
                                e_nsrate = 0.0
                            elif e_etype == "AC_ONLY":
                                e_srate = st.number_input("冷氣單價 (元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(er.get("summerRate") or 5.0), key=f"ed_srate_{pid}")
                                e_ac_pct = st.slider("夏月冷氣佔比 (%)", min_value=30, max_value=90, value=int(e_ac_ratio * 100), step=5, key=f"ed_acpct_{pid}")
                                e_ac_ratio = e_ac_pct / 100.0
                                e_nsrate = e_srate
                            elif e_etype == "FIXED_SEASONAL":
                                es1, es2 = st.columns(2)
                                with es1:
                                    e_srate = st.number_input("夏月單價 (元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(er.get("summerRate", 5.0)), key=f"ed_srate_{pid}")
                                with es2:
                                    e_nsrate = st.number_input("非夏月單價 (元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(er.get("nonSummerRate", 5.0)), key=f"ed_nsrate_{pid}")
                            else:
                                e_srate = st.number_input("全年電費單價 (元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(er.get("summerRate", 5.0)), key=f"ed_srate_{pid}")
                                e_nsrate = e_srate
                            e_shared_fee = st.number_input(
                                "公共電費分攤 (元/月，分租套房公電/梯間電費)",
                                min_value=0,
                                step=50,
                                value=shared_fee_saved,
                                key=f"ed_shared_{pid}",
                            )

                        e_agent = st.number_input("仲介費 (一次性)", min_value=0, step=500, value=int(p.get("agentFee", 0)), key=f"ed_agent_{pid}")

                        if st.button("💾 儲存修改", key=f"save_edit_{pid}", type="primary", use_container_width=True):
                            if not e_name.strip():
                                st.error("物件名稱不可為空！")
                            else:
                                extra_list = [t.strip() for t in re.split(r"[,，、;；\s]+", e_custom_tags) if t.strip()]
                                merged_tags = list(dict.fromkeys(e_tags + extra_list))
                                old_addr = p.get("address", "").strip()
                                new_addr = e_addr.strip()

                                p["name"] = e_name.strip()
                                p["address"] = new_addr
                                p["listingUrl"] = e_url.strip()
                                p["lifeTags"] = merged_tags
                                p["explicitCosts"] = {
                                    "monthlyRent": int(e_rent),
                                    "managementFee": int(e_mgmt),
                                    "waterFee": 0 if e_has_water else int(e_water),
                                    "internetFee": 0 if e_has_net else int(e_fnet),
                                    "parkingFee": int(e_park),
                                }
                                p["includedAmenities"] = {
                                    "hasInternet": e_has_net,
                                    "hasWater": e_has_water,
                                    "hasElectricity": e_has_elec,
                                    "isTopFloorAdd": e_is_top,
                                }
                                p["electricityRule"] = {
                                    "type": e_etype,
                                    "summerRate": float(e_srate),
                                    "nonSummerRate": float(e_nsrate),
                                    "acOnlyRatio": float(e_ac_ratio),
                                    "sharedMonthlyFee": int(e_shared_fee),
                                }
                                p["depositMonths"] = int(e_dep)
                                p["agentFee"] = int(e_agent)

                                spec_entry = data["habits"]["propertySpecific"].get(pid)
                                if spec_entry and (not spec_entry.get("originAddress") or spec_entry.get("originAddress") == old_addr):
                                    spec_entry["originAddress"] = new_addr
                                    st.session_state.pop(f"orig_{pid}", None)

                                save_data(data)
                                st.session_state[edit_mode_key] = False
                                st.success(f"已更新「{p['name']}」的資料！")
                                st.rerun()

    with col_right:
        st.subheader("📝 步驟 B：確認合約涵蓋開關與顯性成本")
        draft = st.session_state.get(
            "parsed_draft",
            {
                "name": "",
                "address": "",
                "listingUrl": "",
                "lifeTags": [],
                "sourceText": "",
                "explicitCosts": {"monthlyRent": 15000, "managementFee": 0, "waterFee": 0, "internetFee": 0, "parkingFee": 0},
                "includedAmenities": {"hasInternet": True, "hasWater": True, "hasElectricity": False, "isTopFloorAdd": False},
                "electricityRule": {"type": "FIXED_FLAT", "summerRate": 5.0, "nonSummerRate": 5.0, "acOnlyRatio": 0.65, "sharedMonthlyFee": 0},
                "depositMonths": 2,
                "agentFee": 0,
                "_parseStatus": {},
            },
        )
        p_status = draft.get("_parseStatus", {})

        n1, n2 = st.columns([1, 1.2])
        with n1:
            prop_name = st.text_input("物件名稱 / 備註標題 *", value=draft["name"], placeholder="例如：大安區六張犁套房")
        with n2:
            if p_status.get("address") == "MISSING":
                st.caption("⚠️ 原文未偵測到完整地址，建議補上以利第二分頁 Map 算通勤")
            prop_address = st.text_input("租屋處地址（自動帶入第二分頁起點）", value=draft.get("address", ""), placeholder="例如：台北市大安區和平東路三段")

        u1, u2 = st.columns([1, 1.2])
        with u1:
            prop_url = st.text_input(
                "租屋網連結 (選填，方便日後點回原網頁)",
                value=draft.get("listingUrl", ""),
                placeholder="https://rent.591.com.tw/...",
            )
        with u2:
            draft_tags = draft.get("lifeTags", [])
            prop_tags = st.multiselect(
                "周圍生活圈標籤 (自動偵測或手動點選)",
                options=LIFE_TAG_OPTIONS,
                default=[t for t in draft_tags if t in LIFE_TAG_OPTIONS],
            )
        prop_custom_tags = st.text_input(
            "自訂補充生活圈標籤 (選填，多個請用頓號或逗號分隔)",
            value="、".join([t for t in draft_tags if t not in LIFE_TAG_OPTIONS]),
            placeholder="例如：近夜市、有Ubike、管理員代收包裹",
        )

        _preview_extra_tags = [t.strip() for t in re.split(r"[,，、;；\s]+", prop_custom_tags) if t.strip()]
        _preview_all_tags = list(dict.fromkeys(prop_tags + _preview_extra_tags))
        if _preview_all_tags:
            chips_html = "".join(
                f"<span style='display:inline-block;background:#EFF6FF;color:#1D4ED8;border:1px solid #BFDBFE;"
                f"border-radius:999px;padding:3px 11px;margin:3px 6px 3px 0;font-size:13px;font-weight:500;'>"
                f"🏷️ {t}</span>"
                for t in _preview_all_tags
            )
            st.markdown(
                f"<div style='background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;padding:8px 12px;margin:4px 0 10px 0;'>"
                f"<div style='font-size:12px;color:#475569;margin-bottom:4px;'>📍 <b>已偵測／選取的周圍生活圈資訊標籤卡片：</b></div>"
                f"{chips_html}</div>",
                unsafe_allow_html=True,
            )
        else:
            st.caption("🏷️ 尚未偵測到周圍生活圈標籤，可於上方下拉選單點選或自行輸入補充。")

        st.markdown("**✅ 合約涵蓋項目開關（勾選後將自動忽略第二分頁的對應個人基準，直接算為 $0）**")
        inc1, inc2, inc3, inc4 = st.columns(4)
        with inc1:
            has_elec = st.checkbox(
                "租金已含電費",
                value=bool(draft["includedAmenities"].get("hasElectricity", False) or draft["electricityRule"]["type"] == "INCLUDED"),
            )
        with inc2:
            has_water = st.checkbox(
                "租金已含水費",
                value=bool(draft["includedAmenities"].get("hasWater", True)),
            )
        with inc3:
            has_net = st.checkbox(
                "租金已含網路",
                value=bool(draft["includedAmenities"].get("hasInternet", True)),
            )
        with inc4:
            is_top = st.checkbox(
                "頂樓加蓋",
                value=bool(draft["includedAmenities"].get("isTopFloorAdd", False)),
            )

        c1, c2 = st.columns(2)
        with c1:
            if p_status.get("monthlyRent") == "MISSING":
                st.caption("⚠️ 未自動偵測到租金，請確認")
            rent_val = st.number_input("月租金 (元) *", min_value=0, step=500, value=int(draft["explicitCosts"]["monthlyRent"]))
            water_val = st.number_input(
                "固定水費 (元/月)",
                min_value=0,
                step=50,
                value=0 if has_water else (int(ec.get("waterFee") or 0) or 100),
                disabled=has_water,
            )
            parking_val = st.number_input("車位費 (元/月)", min_value=0, step=100, value=int(draft["explicitCosts"]["parkingFee"]))

        with c2:
            if p_status.get("managementFee") == "MISSING":
                st.caption("⚠️ 未偵測到管理費，預設為 0")
            mgmt_val = st.number_input("管理費 (元/月)", min_value=0, step=100, value=int(draft["explicitCosts"]["managementFee"]))
            fixed_net_val = st.number_input(
                "房東固定收網路費 (元/月)",
                min_value=0,
                step=50,
                value=0 if has_net else int(draft["explicitCosts"]["internetFee"]),
                disabled=has_net,
            )
            deposit_m = st.number_input("押金月數", min_value=0, max_value=6, value=int(draft["depositMonths"]))

        st.markdown("**⚡ 電費計價方式與公共電費分攤**")
        if has_elec:
            st.info("💡 已勾選「租金已含電費」，試算時此物件電費將自動設為 **$0**。")
            elec_type = "INCLUDED"
            s_rate = 0.0
            ns_rate = 0.0
            ac_ratio = 0.65
            shared_fee_val = 0
        else:
            if p_status.get("electricity") == "MISSING":
                st.warning("⚠️ 原文未明確寫出電費費率，請手動選擇正確計費方式！")

            elec_options = ["FIXED_FLAT", "FIXED_SEASONAL", "TAIPOWER", "AC_ONLY"]
            elec_labels = {
                "FIXED_FLAT": "全年單一度數費率 (例如：一度 5 元)",
                "FIXED_SEASONAL": "夏月 / 非夏月不同費率 (例如：夏6元 / 非夏5元)",
                "TAIPOWER": "依台電帳單累進計費",
                "AC_ONLY": "僅冷氣電費另計 (其他一般用電已包)",
            }
            raw_etype = draft["electricityRule"]["type"]
            default_idx = elec_options.index(raw_etype) if raw_etype in elec_options else 0
            elec_type = st.selectbox("電費類型", options=elec_options, format_func=lambda x: elec_labels[x], index=default_idx)

            ac_ratio = 0.65
            if elec_type == "TAIPOWER":
                st.caption("將依據第二分頁設定的每月用電度數，套用台電住宅非營業用累進級距試算。")
                s_rate = 0.0
                ns_rate = 0.0
            elif elec_type == "AC_ONLY":
                ec1, ec2 = st.columns(2)
                with ec1:
                    s_rate = st.number_input("冷氣電費單價 (元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(draft["electricityRule"]["summerRate"] or 5.0))
                with ec2:
                    ac_pct = st.slider("夏月冷氣佔總用電比例 (%)", min_value=30, max_value=90, value=int(draft["electricityRule"].get("acOnlyRatio", 0.65) * 100), step=5)
                ac_ratio = ac_pct / 100.0
                ns_rate = s_rate
            elif elec_type == "FIXED_SEASONAL":
                ec1, ec2 = st.columns(2)
                with ec1:
                    s_rate = st.number_input("夏月單價 (6~9月 元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(draft["electricityRule"]["summerRate"]))
                with ec2:
                    ns_rate = st.number_input("非夏月單價 (10~5月 元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(draft["electricityRule"]["nonSummerRate"]))
            else:
                s_rate = st.number_input("全年電費單價 (元/度)", min_value=0.0, max_value=20.0, step=0.5, value=float(draft["electricityRule"]["summerRate"]))
                ns_rate = s_rate

            shared_fee_val = st.number_input(
                "公共電費分攤 (元/月，分租套房公電/走廊電費，無則填0)",
                min_value=0,
                step=50,
                value=int(draft["electricityRule"].get("sharedMonthlyFee", 0) or 0),
            )

        agent_fee = st.number_input("仲介費 (一次性，無則填0)", min_value=0, step=500, value=int(draft["agentFee"]))

        if st.button("💾 儲存此房屋資訊", type="primary", use_container_width=True):
            if not prop_name.strip():
                st.error("請輸入物件名稱！")
            else:
                new_id = f"prop_{int(datetime.now().timestamp() * 1000)}"
                clean_addr = prop_address.strip()
                extra_new_tags = [t.strip() for t in re.split(r"[,，、;；\s]+", prop_custom_tags) if t.strip()]
                merged_new_tags = list(dict.fromkeys(prop_tags + extra_new_tags))
                new_prop = {
                    "id": new_id,
                    "name": prop_name.strip(),
                    "address": clean_addr,
                    "listingUrl": prop_url.strip(),
                    "lifeTags": merged_new_tags,
                    "sourceText": draft.get("sourceText", ""),
                    "explicitCosts": {
                        "monthlyRent": rent_val,
                        "managementFee": mgmt_val,
                        "waterFee": 0 if has_water else water_val,
                        "internetFee": 0 if has_net else fixed_net_val,
                        "parkingFee": parking_val,
                    },
                    "includedAmenities": {
                        "hasInternet": has_net,
                        "hasWater": has_water,
                        "hasElectricity": has_elec,
                        "isTopFloorAdd": is_top,
                    },
                    "electricityRule": {
                        "type": elec_type,
                        "summerRate": s_rate,
                        "nonSummerRate": ns_rate,
                        "acOnlyRatio": ac_ratio,
                        "sharedMonthlyFee": int(shared_fee_val),
                    },
                    "depositMonths": deposit_m,
                    "agentFee": agent_fee,
                }
                data["properties"].append(new_prop)
                data["habits"]["propertySpecific"][new_id] = {
                    "mainTransport": "機車",
                    "mainTransportCustom": "",
                    "subTransport": "無",
                    "subTransportCustom": "",
                    "originAddress": clean_addr,
                    "destAddress": "",
                    "oneWayKm": 5.0,
                    "workDaysPerMonth": int(consts["DEFAULT_WORK_DAYS"]),
                    "monthlyCommuteCost": 300,
                    "extraDestinations": [],
                    "calcNote": "預設估算",
                }
                save_data(data)
                if "parsed_draft" in st.session_state:
                    del st.session_state["parsed_draft"]
                st.success(f"已成功儲存「{prop_name}」！起點地址已同步帶入第二分頁。")
                st.rerun()

# ------------------------------------------
# TAB 2: 用電習慣、多地通勤與常數設定
# ------------------------------------------
with tab2:
    st.subheader("⚡ 全域個人生活習慣基準與冷氣時數估算")
    st.caption("支援直接調整夏/非夏月度數，或透過下方「冷氣每日時數與瓦數滑桿」一鍵換算每月冷氣度數，並可查看台電累進級距拆解。")

    preset_col1, preset_col2, preset_col3, info_col = st.columns([3, 3, 3, 0.7])
    gh = data["habits"]["globalHabits"]

    with preset_col1:
        if st.button("🌱 省電上班族 (夏250 / 非夏120度)", use_container_width=True):
            gh["summerMonthlyKwh"] = 250
            gh["nonSummerMonthlyKwh"] = 120
            save_data(data)
            st.rerun()
    with preset_col2:
        if st.button("❄️ 一般冷氣族 (夏450 / 非夏200度)", use_container_width=True):
            gh["summerMonthlyKwh"] = 450
            gh["nonSummerMonthlyKwh"] = 200
            save_data(data)
            st.rerun()
    with preset_col3:
        if st.button("🧊 居家辦公/整天冷氣 (夏750 / 非夏320度)", use_container_width=True):
            gh["summerMonthlyKwh"] = 750
            gh["nonSummerMonthlyKwh"] = 320
            save_data(data)
            st.rerun()
    with info_col:
        with st.popover("❓", use_container_width=True):
            st.markdown("**🌱 省電上班族 (夏250 / 非夏120度)**")
            st.write("適合白天在公司、僅晚間與睡眠時間在家的單人或小家庭：")
            st.markdown("""
- **冷氣習慣**：夏天睡前開定時 2～4 小時（27°C 以上搭電風扇）；非夏月幾乎不開冷氣。
- **家電使用**：小冰箱、洗澡前才開電熱水器、筆電與手機充電，極少自己開伙。
            """)
            st.divider()
            st.markdown("**❄️ 一般冷氣族 (夏450 / 非夏200度)**")
            st.write("適合晚間回家常開冷氣、週末部分時間在家的通勤族：")
            st.markdown("""
- **冷氣習慣**：夏天晚上回家到睡前或整夜開冷氣（約 6～10 小時）；非夏月偶爾開冷氣或除濕。
- **家電使用**：冰箱、電熱水器、洗衣機與烘衣/除濕機正常使用，偶爾開伙。
            """)
            st.divider()
            st.markdown("**🧊 居家辦公/整天冷氣 (夏750 / 非夏320度)**")
            st.write("適合在家工作、全天候待在室內或對溫度較敏感的族群：")
            st.markdown("""
- **冷氣習慣**：夏天幾乎全天或長時間開冷氣；非夏月白天或睡前也常開冷氣。
- **家電使用**：多台螢幕/電腦長時間運作，冰箱、除濕機、電器與開伙頻率較高。
            """)

    # 冷氣與高耗電家電直覺估算器
    with st.expander("❄️ 冷氣與常用吃電家電估算滑桿（可一鍵套用至夏月/非夏月度數）"):
        ac_c1, ac_c2, ac_c3, ac_c4 = st.columns(4)
        with ac_c1:
            ac_h_summer = st.slider(
                "夏月每日吹冷氣時數 (hr/天)",
                min_value=0.0,
                max_value=24.0,
                step=0.5,
                value=float(gh.get("acDailyHoursSummer", 8.0)),
            )
        with ac_c2:
            ac_h_nonsummer = st.slider(
                "非夏月每日吹冷氣時數 (hr/天)",
                min_value=0.0,
                max_value=24.0,
                step=0.5,
                value=float(gh.get("acDailyHoursNonSummer", 2.0)),
            )
        with ac_c3:
            ac_watts = st.slider(
                "冷氣平均功率 (W)",
                min_value=600,
                max_value=2500,
                step=100,
                value=int(gh.get("acWatts", 1200)),
            )
        with ac_c4:
            ac_days = st.slider(
                "每月開冷氣天數 (天)",
                min_value=1,
                max_value=31,
                step=1,
                value=int(gh.get("acDaysPerMonth", 28)),
            )

        est_ac_summer = estimate_ac_monthly_kwh(ac_h_summer, ac_watts, ac_days)
        est_ac_nonsummer = estimate_ac_monthly_kwh(ac_h_nonsummer, ac_watts, ac_days)

        st.divider()
        st.markdown("**🔌 可自選附加吃電家電滑桿（勾選要納入估算的家電）**")
        sel_a1, sel_a2, sel_a3, sel_a4 = st.columns(4)
        with sel_a1:
            use_heater = st.checkbox("🚿 儲熱式電熱水器", value=bool(gh.get("useWaterHeater", False)))
        with sel_a2:
            use_dehumid = st.checkbox("💧 除濕機", value=bool(gh.get("useDehumidifier", False)))
        with sel_a3:
            use_cooker = st.checkbox("🍳 高功率自煮家電", value=bool(gh.get("useCooker", False)))
        with sel_a4:
            use_pc = st.checkbox("🖥️ 桌機／電競主機", value=bool(gh.get("usePc", False)))

        def _calc_heater_season_kwh(mode_label: str, hours_val: float, shower_times: int) -> int:
            if mode_label == "僅洗澡前加熱(次數)":
                return round(shower_times * 30 * 1.5)
            if hours_val == 0:
                return 175
            return round(hours_val * 30 * 0.35)

        heater_kwh_summer = 0
        heater_kwh_nonsummer = 0
        if use_heater:
            st.markdown("##### 🚿 儲熱式電熱水器（支援季節差異）")
            h_season_mode = st.radio(
                "電熱水器季節設定方式",
                options=["全年相同", "夏月 / 非夏月分開"],
                index=0 if gh.get("heaterSeasonMode", "夏月 / 非夏月分開") == "全年相同" else 1,
                horizontal=True,
                key="h_season_mode",
            )

            def _render_heater_sub(prefix: str, title: str):
                st.caption(f"**{title}**")
                c_m, c_s = st.columns([1.2, 1.8])
                with c_m:
                    m_choice = st.radio(
                        f"{title}計費模式",
                        options=["開機時數估算", "僅洗澡前加熱(次數)"],
                        index=0 if gh.get(f"{prefix}HeaterMode", "開機時數估算") == "開機時數估算" else 1,
                        key=f"{prefix}_h_mode",
                    )
                with c_s:
                    if m_choice == "開機時數估算":
                        h_val = st.slider(
                            f"{title}每日開機時數 (0=全天保溫)",
                            min_value=0.0,
                            max_value=24.0,
                            step=0.5,
                            value=float(gh.get(f"{prefix}HeaterHours", 6.0 if prefix == "summer" else 8.0)),
                            key=f"{prefix}_h_hours",
                        )
                        s_val = int(gh.get(f"{prefix}ShowerTimes", 1))
                        kwh_out = _calc_heater_season_kwh(m_choice, h_val, s_val)
                        if h_val == 0:
                            st.caption("全天不關電源保溫：約 **175 度/月**（參考區間 150～200 度）")
                        else:
                            st.caption(f"公式 `{h_val:g} hr × 30天 × 0.35度` = **{kwh_out} 度/月**")
                    else:
                        s_val = st.slider(
                            f"{title}每人每日洗澡次數",
                            min_value=1,
                            max_value=4,
                            step=1,
                            value=int(gh.get(f"{prefix}ShowerTimes", 1)),
                            key=f"{prefix}_h_shower",
                        )
                        h_val = float(gh.get(f"{prefix}HeaterHours", 6.0))
                        kwh_out = _calc_heater_season_kwh(m_choice, h_val, s_val)
                        st.caption(f"公式 `{s_val}次 × 30天 × 1.5度` = **{kwh_out} 度/月**")
                return kwh_out

            if h_season_mode == "全年相同":
                same_h = _render_heater_sub("summer", "全年共用")
                heater_kwh_summer = same_h
                heater_kwh_nonsummer = same_h
            else:
                hs_col, hns_col = st.columns(2)
                with hs_col:
                    heater_kwh_summer = _render_heater_sub("summer", "☀️ 夏月 (6~9月)")
                with hns_col:
                    heater_kwh_nonsummer = _render_heater_sub("nonsummer", "🌤️ 非夏月 (10~5月)")

        dehumid_kwh_summer = 0
        dehumid_kwh_nonsummer = 0
        if use_dehumid:
            st.markdown("##### 💧 除濕機（支援季節頻率與時數）")
            d_season_mode = st.radio(
                "除濕機季節設定方式",
                options=["夏月 / 非夏月分開", "全年相同"],
                index=0 if gh.get("dehumidSeasonMode", "夏月 / 非夏月分開") == "夏月 / 非夏月分開" else 1,
                horizontal=True,
                key="d_season_mode",
            )

            def _render_dehumid_sub(prefix: str, title: str, def_h: float, def_days: int):
                st.caption(f"**{title}**")
                dc1, dc2 = st.columns(2)
                with dc1:
                    d_h = st.slider(
                        f"{title}每日時數 (hr/天)",
                        min_value=0.0,
                        max_value=24.0,
                        step=1.0,
                        value=float(gh.get(f"{prefix}DehumidHours", def_h)),
                        key=f"{prefix}_d_hours",
                    )
                with dc2:
                    d_days = st.slider(
                        f"{title}每月使用天數 (天/月)",
                        min_value=0,
                        max_value=31,
                        step=1,
                        value=int(gh.get(f"{prefix}DehumidDays", def_days)),
                        key=f"{prefix}_d_days",
                    )
                kwh_out = round(d_h * d_days * 0.2)
                st.caption(f"公式 `{d_h:g} hr × {d_days}天 × 0.2度` = **{kwh_out} 度/月**")
                return kwh_out

            if d_season_mode == "全年相同":
                same_d = _render_dehumid_sub("nonsummer", "全年共用", 4.0, 20)
                dehumid_kwh_summer = same_d
                dehumid_kwh_nonsummer = same_d
            else:
                ds_col, dns_col = st.columns(2)
                with ds_col:
                    dehumid_kwh_summer = _render_dehumid_sub("summer", "☀️ 夏月 (6~9月)", 2.0, 15)
                with dns_col:
                    dehumid_kwh_nonsummer = _render_dehumid_sub("nonsummer", "🌤️ 非夏月 (10~5月)", 6.0, 25)

        cooker_kwh = 0
        if use_cooker:
            st.markdown("##### 🍳 高功率自煮家電（電磁爐／氣炸鍋／快煮鍋，依每週次數加權）")
            ck1, ck2 = st.columns(2)
            with ck1:
                cooker_weekly_times = st.slider(
                    "每週使用幾次 (次/週)",
                    min_value=0.0,
                    max_value=21.0,
                    step=0.5,
                    value=float(gh.get("cookerWeeklyTimes", 3.0)),
                    key="cooker_weekly_times",
                )
            with ck2:
                cooker_mins_per_use = st.slider(
                    "每次使用分鐘數 (分鐘/次)",
                    min_value=10,
                    max_value=120,
                    step=5,
                    value=int(gh.get("cookerMinsPerUse", 30)),
                    key="cooker_mins_per_use",
                )
            weeks_factor = float(consts.get("WEEKS_PER_MONTH", 4.33))
            monthly_cook_hours = cooker_weekly_times * weeks_factor * (cooker_mins_per_use / 60.0)
            cooker_kwh = round(monthly_cook_hours * 1.3)
            st.caption(
                f"每週 {cooker_weekly_times:g} 次 × {weeks_factor:g} 週/月 × {cooker_mins_per_use/60:g} hr/次 "
                f"(約 {monthly_cook_hours:.1f} hr/月) × 1.3度 = **{cooker_kwh} 度/月**"
            )

        pc_kwh = 0
        if use_pc:
            st.markdown("##### 🖥️ 桌上型電腦／電競主機")
            pc_c1, pc_c2 = st.columns([1.2, 1.8])
            with pc_c1:
                pc_type = st.selectbox(
                    "電腦類型",
                    options=["桌機/電競主機 (0.3度/hr)", "一般文書筆電 (0.05度/hr)"],
                    index=0 if gh.get("pcType", "桌機") == "桌機" else 1,
                    key="pc_type_sel",
                )
            with pc_c2:
                pc_hours = st.slider(
                    "電腦每日使用時數 (hr/天)",
                    min_value=0.0,
                    max_value=24.0,
                    step=1.0,
                    value=float(gh.get("pcDailyHours", 3.0)),
                    key="pc_hours_slider",
                )
            rate_per_hr = 0.3 if "桌機" in pc_type else 0.05
            pc_kwh = round(pc_hours * 30 * rate_per_hr)
            st.caption(f"電腦公式 `{pc_hours:g} hr × 30天 × {rate_per_hr:g}度` = **{pc_kwh} 度/月**")

        extra_summer_kwh = heater_kwh_summer + dehumid_kwh_summer + cooker_kwh + pc_kwh
        extra_nonsummer_kwh = heater_kwh_nonsummer + dehumid_kwh_nonsummer + cooker_kwh + pc_kwh
        est_total_summer = est_ac_summer + 110 + extra_summer_kwh
        est_total_nonsummer = est_ac_nonsummer + 110 + extra_nonsummer_kwh

        st.info(
            f"估算冷氣耗電：夏月約 **{est_ac_summer} 度/月**、非夏月約 **{est_ac_nonsummer} 度/月**；"
            f"附加家電小計：夏月 **{extra_summer_kwh} 度/月**、非夏月 **{extra_nonsummer_kwh} 度/月**（基本家電 110 度另計）。\n\n"
            f"👉 預估總月用電：夏月約 **{est_total_summer} 度**、非夏月約 **{est_total_nonsummer} 度**。"
        )
        if st.button("⚡ 套用「冷氣＋選定家電＋基本家電預估度數」至下方表單"):
            gh["acDailyHoursSummer"] = ac_h_summer
            gh["acDailyHoursNonSummer"] = ac_h_nonsummer
            gh["acWatts"] = ac_watts
            gh["acDaysPerMonth"] = ac_days
            gh["useWaterHeater"] = use_heater
            gh["useDehumidifier"] = use_dehumid
            gh["useCooker"] = use_cooker
            gh["usePc"] = use_pc
            gh["cookerWeeklyTimes"] = cooker_weekly_times if use_cooker else gh.get("cookerWeeklyTimes", 3.0)
            gh["cookerMinsPerUse"] = cooker_mins_per_use if use_cooker else gh.get("cookerMinsPerUse", 30)
            gh["summerMonthlyKwh"] = est_total_summer
            gh["nonSummerMonthlyKwh"] = est_total_nonsummer
            save_data(data)
            st.rerun()

        pc_kwh = 0
        if use_pc:
            pc_c1, pc_c2 = st.columns([1.2, 1.8])
            with pc_c1:
                pc_type = st.selectbox(
                    "電腦類型",
                    options=["桌機/電競主機 (0.3度/hr)", "一般文書筆電 (0.05度/hr)"],
                    index=0 if gh.get("pcType", "桌機") == "桌機" else 1,
                )
            with pc_c2:
                pc_hours = st.slider(
                    "電腦每日使用時數 (hr/天)",
                    min_value=0.0,
                    max_value=24.0,
                    step=1.0,
                    value=float(gh.get("pcDailyHours", 3.0)),
                )
            rate_per_hr = 0.3 if "桌機" in pc_type else 0.05
            pc_kwh = round(pc_hours * 30 * rate_per_hr)
            st.caption(f"電腦公式 `{pc_hours:g} hr × 30天 × {rate_per_hr:g}度` = **{pc_kwh} 度/月**")

        extra_summer_kwh = heater_kwh_summer + dehumid_kwh_summer + cooker_kwh + pc_kwh
        extra_nonsummer_kwh = heater_kwh_nonsummer + dehumid_kwh_nonsummer + cooker_kwh + pc_kwh
        est_total_summer = est_ac_summer + 110 + extra_summer_kwh
        est_total_nonsummer = est_ac_nonsummer + 110 + extra_nonsummer_kwh

        st.info(
            f"估算冷氣耗電：夏月約 **{est_ac_summer} 度/月**、非夏月約 **{est_ac_nonsummer} 度/月**；"
            f"附加家電小計：夏月 **{extra_summer_kwh} 度/月**、非夏月 **{extra_nonsummer_kwh} 度/月**（基本家電 110 度另計）。\n\n"
            f"👉 預估總月用電：夏月約 **{est_total_summer} 度**、非夏月約 **{est_total_nonsummer} 度**。"
        )
        key="apply_appliances_kwh_btn"
        if st.button("⚡ 套用「冷氣＋選定家電＋基本家電預估度數」至下方表單", key="apply_appliances_kwh_btn"):
            gh["acDailyHoursSummer"] = ac_h_summer
            gh["acDailyHoursNonSummer"] = ac_h_nonsummer
            gh["acWatts"] = ac_watts
            gh["acDaysPerMonth"] = ac_days
            gh["useWaterHeater"] = use_heater
            gh["useDehumidifier"] = use_dehumid
            gh["useCooker"] = use_cooker
            gh["usePc"] = use_pc
            gh["summerMonthlyKwh"] = est_total_summer
            gh["nonSummerMonthlyKwh"] = est_total_nonsummer
            save_data(data)
            st.rerun()

    with st.form("global_habits_form"):
        hc1, hc2, hc3, hc4 = st.columns(4)
        with hc1:
            s_kwh = st.number_input("夏月用電 (6~9月 度/月)", min_value=0, step=10, value=int(gh["summerMonthlyKwh"]))
        with hc2:
            ns_kwh = st.number_input("非夏月用電 (10~5月 度/月)", min_value=0, step=10, value=int(gh["nonSummerMonthlyKwh"]))
        with hc3:
            net_need = st.number_input("無附網路自辦月費 (元)", min_value=0, step=50, value=int(gh["neededInternetCost"]))
        with hc4:
            misc_need = st.number_input("其他每月雜支 (元)", min_value=0, step=100, value=int(gh.get("monthlyMiscCost", 0)))

        if st.form_submit_button("💾 儲存全域生活習慣", type="primary"):
            gh["summerMonthlyKwh"] = int(s_kwh)
            gh["nonSummerMonthlyKwh"] = int(ns_kwh)
            gh["neededInternetCost"] = int(net_need)
            gh["monthlyMiscCost"] = int(misc_need)
            save_data(data)
            st.success("已更新全域生活習慣設定！")

    # 台電累進級距明細拆解預覽
    with st.expander("📊 台電住宅累進級距明細拆解（依目前夏月 / 非夏月度數）"):
        tp_c1, tp_c2 = st.columns(2)
        with tp_c1:
            st.markdown(f"**☀️ 夏月級距拆解（{int(gh['summerMonthlyKwh'])} 度）**")
            s_rows = get_taipower_tier_breakdown(int(gh["summerMonthlyKwh"]), is_summer=True)
            if s_rows:
                df_s = pd.DataFrame(s_rows)
                st.dataframe(df_s, use_container_width=True, hide_index=True)
                st.caption(f"夏月台電試算小計：**${sum(r['級距小計 (元)'] for r in s_rows):,} 元**")
            else:
                st.caption("目前夏月用電為 0 度。")
        with tp_c2:
            st.markdown(f"**🌤️ 非夏月級距拆解（{int(gh['nonSummerMonthlyKwh'])} 度）**")
            ns_rows = get_taipower_tier_breakdown(int(gh["nonSummerMonthlyKwh"]), is_summer=False)
            if ns_rows:
                df_ns = pd.DataFrame(ns_rows)
                st.dataframe(df_ns, use_container_width=True, hide_index=True)
                st.caption(f"非夏月台電試算小計：**${sum(r['級距小計 (元)'] for r in ns_rows):,} 元**")
            else:
                st.caption("目前非夏月用電為 0 度。")

    st.divider()
    st.subheader("⚙️ 可調油耗、油價與月票常數設定")
    with st.expander("🔧 調整機車油耗、汽車油耗、油價與 TPASS 月票費率"):
        fc1, fc2, fc3, fc4 = st.columns(4)
        with fc1:
            c_scooter = st.number_input("機車油耗 (km/L)", min_value=5.0, max_value=80.0, step=1.0, value=float(consts["SCOOTER_KM_PER_L"]))
        with fc2:
            c_car = st.number_input("汽車油耗 (km/L)", min_value=4.0, max_value=40.0, step=0.5, value=float(consts["CAR_KM_PER_L"]))
        with fc3:
            c_fuel = st.number_input("油價 (元/L)", min_value=10.0, max_value=80.0, step=0.5, value=float(consts["FUEL_PRICE_PER_L"]))
        with fc4:
            c_tpass = st.number_input("TPASS 月票費率 (元/月)", min_value=0, max_value=5000, step=50, value=int(consts["TPASS_MONTHLY_RATE"]))

        if st.button("💾 儲存常數設定"):
            data["constants"]["SCOOTER_KM_PER_L"] = float(c_scooter)
            data["constants"]["CAR_KM_PER_L"] = float(c_car)
            data["constants"]["FUEL_PRICE_PER_L"] = float(c_fuel)
            data["constants"]["TPASS_MONTHLY_RATE"] = int(c_tpass)
            save_data(data)
            st.success("已更新油耗、油價與月票常數！")
            st.rerun()

    st.divider()
    st.subheader("🗺️ 各房屋專屬通勤與多目的地加權試算")
    with st.expander("🔑 Google Maps API Key 設定（選填：未填仍可使用內建免費地圖座標自動算距離）"):
        gmap_key_input = st.text_input(
            "填入 Google Maps Directions API Key 可取得即時精準路網距離：",
            value=data.get("googleMapsApiKey", ""),
            type="password",
        )
        if st.button("儲存 API Key"):
            data["googleMapsApiKey"] = gmap_key_input.strip()
            save_data(data)
            st.success("已儲存 API Key 設定。")

    if not data["properties"]:
        st.info("請先在第一分頁新增至少一間房屋。")
    else:
        for p in data["properties"]:
            pid = p["id"]
            default_origin = p.get("address", "")
            spec = data["habits"]["propertySpecific"].setdefault(
                pid,
                {
                    "mainTransport": "機車",
                    "mainTransportCustom": "",
                    "subTransport": "無",
                    "subTransportCustom": "",
                    "originAddress": default_origin,
                    "destAddress": "",
                    "oneWayKm": 5.0,
                    "workDaysPerMonth": int(consts["DEFAULT_WORK_DAYS"]),
                    "monthlyCommuteCost": 300,
                    "extraDestinations": [],
                    "calcNote": "",
                },
            )
            if not spec.get("originAddress") and default_origin:
                spec["originAddress"] = default_origin
            spec.setdefault("extraDestinations", [])

            with st.container(border=True):
                st.markdown(f"### 🏠 {p['name']}")
                r1_c1, r1_c2 = st.columns(2)

                with r1_c1:
                    saved_main = spec.get("mainTransport", "機車")
                    main_idx = MAIN_MODES.index(saved_main) if saved_main in MAIN_MODES else 0
                    sel_main = st.selectbox("主交通方式", options=MAIN_MODES, index=main_idx, key=f"main_m_{pid}")
                    if sel_main == "其他(自行輸入)":
                        custom_main = st.text_input(
                            "請手 KEY 主交通方式名稱",
                            value=spec.get("mainTransportCustom", ""),
                            placeholder="例如：高鐵 / 客運 / Uber",
                            key=f"main_c_{pid}",
                        )
                        effective_main = custom_main.strip() or "自訂主交通"
                    else:
                        custom_main = ""
                        effective_main = sel_main

                with r1_c2:
                    saved_sub = spec.get("subTransport", "無")
                    sub_idx = SUB_MODES.index(saved_sub) if saved_sub in SUB_MODES else 0
                    sel_sub = st.selectbox("副交通方式（轉乘接駁）", options=SUB_MODES, index=sub_idx, key=f"sub_m_{pid}")
                    if sel_sub == "其他(自行輸入)":
                        custom_sub = st.text_input(
                            "請手 KEY 副交通方式名稱",
                            value=spec.get("subTransportCustom", ""),
                            placeholder="例如：YouBike / 社區接駁車",
                            key=f"sub_c_{pid}",
                        )
                        effective_sub = custom_sub.strip() or "自訂副交通"
                    else:
                        custom_sub = ""
                        effective_sub = sel_sub

                r2_c1, r2_c2, r2_c3 = st.columns([1.3, 1.3, 0.8])
                with r2_c1:
                    origin_addr = st.text_input(
                        "常用起地（預設帶入房屋地址）",
                        value=spec.get("originAddress", default_origin),
                        key=f"orig_{pid}",
                    )
                with r2_c2:
                    dest_addr = st.text_input(
                        "常用迄地（公司/學校地址）",
                        value=spec.get("destAddress", ""),
                        placeholder="例如：台北市信義區市府路45號",
                        key=f"dest_{pid}",
                    )
                with r2_c3:
                    st.write("")
                    st.write("")
                    map_btn = st.button("📍 Map 自動試算路徑與成本", key=f"map_btn_{pid}", use_container_width=True)

                # 多目的地通勤設定（健身房、補習班、伴侶住處等，按每週頻率加權）
                with st.expander(f"🧭 多目的地通勤加權設定（目前 {len(spec['extraDestinations'])} 個常去地點）"):
                    st.caption("可新增健身房、補習班或伴侶住處等常去地點，系統將依「每週頻率 × 4.33 週/月」加權算入每月通勤費。")
                    updated_extras = []
                    for d_idx, d_item in enumerate(spec["extraDestinations"]):
                        dc1, dc2, dc3, dc4, dc5 = st.columns([1.2, 1.0, 0.8, 0.8, 0.6])
                        with dc1:
                            d_label = st.text_input("地點名稱", value=d_item.get("label", ""), placeholder="健身房/補習班/伴侶家", key=f"ed_lbl_{pid}_{d_idx}")
                        with dc2:
                            d_mode = st.selectbox(
                                "交通方式",
                                options=EXTRA_DEST_MODES,
                                index=EXTRA_DEST_MODES.index(d_item.get("mode", "機車")) if d_item.get("mode", "機車") in EXTRA_DEST_MODES else 0,
                                key=f"ed_mode_{pid}_{d_idx}",
                            )
                        with dc3:
                            d_km = st.number_input("單程(km)", min_value=0.0, max_value=200.0, step=0.5, value=float(d_item.get("oneWayKm", 3.0)), key=f"ed_km_{pid}_{d_idx}")
                        with dc4:
                            d_freq = st.number_input("每週幾次", min_value=0.5, max_value=14.0, step=0.5, value=float(d_item.get("weeklyVisits", 2.0)), key=f"ed_freq_{pid}_{d_idx}")
                        with dc5:
                            st.write("")
                            st.write("")
                            rem_clicked = st.button("移除", key=f"ed_rem_{pid}_{d_idx}")
                        if not rem_clicked:
                            updated_extras.append(
                                {
                                    "label": d_label.strip() or f"常去地點{d_idx+1}",
                                    "addressOrNote": d_item.get("addressOrNote", ""),
                                    "mode": d_mode,
                                    "oneWayKm": float(d_km),
                                    "weeklyVisits": float(d_freq),
                                }
                            )
                    if len(updated_extras) != len(spec["extraDestinations"]):
                        spec["extraDestinations"] = updated_extras
                        save_data(data)
                        st.rerun()

                    add_c1, add_c2, add_c3, add_c4, add_c5 = st.columns([1.2, 1.0, 0.8, 0.8, 0.6])
                    with add_c1:
                        new_d_lbl = st.text_input("新增地點", value="", placeholder="例如：健身房", key=f"new_dlbl_{pid}")
                    with add_c2:
                        new_d_mode = st.selectbox("方式", options=EXTRA_DEST_MODES, index=0, key=f"new_dmode_{pid}")
                    with add_c3:
                        new_d_km = st.number_input("單程km", min_value=0.0, max_value=200.0, step=0.5, value=3.0, key=f"new_dkm_{pid}")
                    with add_c4:
                        new_d_freq = st.number_input("每週次", min_value=0.5, max_value=14.0, step=0.5, value=3.0, key=f"new_dfreq_{pid}")
                    with add_c5:
                        st.write("")
                        st.write("")
                        if st.button("➕ 加入", key=f"add_dest_{pid}", use_container_width=True):
                            spec["extraDestinations"].append(
                                {
                                    "label": new_d_lbl.strip() or "常去地點",
                                    "addressOrNote": "",
                                    "mode": new_d_mode,
                                    "oneWayKm": float(new_d_km),
                                    "weeklyVisits": float(new_d_freq),
                                }
                            )
                            save_data(data)
                            st.rerun()

                if f"_pending_km_{pid}" in st.session_state:
                    st.session_state[f"km_{pid}"] = float(st.session_state.pop(f"_pending_km_{pid}"))
                elif f"km_{pid}" not in st.session_state:
                    st.session_state[f"km_{pid}"] = float(spec.get("oneWayKm", 5.0))

                if f"wdays_{pid}" not in st.session_state:
                    st.session_state[f"wdays_{pid}"] = int(spec.get("workDaysPerMonth", consts["DEFAULT_WORK_DAYS"]))

                if f"_pending_cost_{pid}" in st.session_state:
                    st.session_state[f"cost_{pid}"] = int(st.session_state.pop(f"_pending_cost_{pid}"))
                elif f"cost_{pid}" not in st.session_state:
                    st.session_state[f"cost_{pid}"] = int(spec.get("monthlyCommuteCost", 0))

                r3_c1, r3_c2, r3_c3, r3_c4 = st.columns([0.9, 0.85, 1.05, 1.4])
                with r3_c1:
                    km_val = st.number_input("單程距離 (公里)", min_value=0.0, max_value=200.0, step=0.5, key=f"km_{pid}")
                with r3_c2:
                    work_days_val = st.number_input("每月通勤天數 (天)", min_value=1, max_value=31, key=f"wdays_{pid}")
                with r3_c3:
                    cost_val = st.number_input("每月交通/油錢總計 (元)", min_value=0, step=50, key=f"cost_{pid}")
                with r3_c4:
                    st.write("")
                    st.write("")
                    b_recalc, b_save_row = st.columns(2)
                    with b_recalc:
                        if st.button("🔄 依公里與多地重算", key=f"recalc_{pid}", use_container_width=True):
                            est_cost, est_note = calculate_combined_commute(
                                effective_main,
                                effective_sub,
                                km_val,
                                int(work_days_val),
                                extra_destinations=spec["extraDestinations"],
                                consts=consts,
                            )
                            spec["originAddress"] = origin_addr
                            spec["destAddress"] = dest_addr
                            spec["mainTransport"] = sel_main
                            spec["mainTransportCustom"] = custom_main
                            spec["subTransport"] = sel_sub
                            spec["subTransportCustom"] = custom_sub
                            spec["oneWayKm"] = km_val
                            spec["workDaysPerMonth"] = int(work_days_val)
                            spec["monthlyCommuteCost"] = int(est_cost)
                            spec["calcNote"] = f"依單程 {km_val}km × {int(work_days_val)}天 計算｜{est_note}"
                            st.session_state[f"_pending_cost_{pid}"] = int(est_cost)
                            save_data(data)
                            st.rerun()
                    with b_save_row:
                        if st.button("💾 儲存此屋設定", key=f"save_row_{pid}", type="primary", use_container_width=True):
                            spec["originAddress"] = origin_addr
                            spec["destAddress"] = dest_addr
                            spec["mainTransport"] = sel_main
                            spec["mainTransportCustom"] = custom_main
                            spec["subTransport"] = sel_sub
                            spec["subTransportCustom"] = custom_sub
                            spec["oneWayKm"] = km_val
                            spec["workDaysPerMonth"] = int(work_days_val)
                            spec["monthlyCommuteCost"] = int(cost_val)
                            save_data(data)
                            st.success("已儲存！")

                if map_btn:
                    with st.spinner("正在透過 OSRM 免金鑰路網計算起訖距離與主副交通成本..."):
                        osrm_km, osrm_err = fetch_osrm_route_km(
                            origin_addr,
                            dest_addr,
                            mode=effective_main,
                        )
                        if osrm_km is not None:
                            km = float(osrm_km)
                            est_cost, est_note = calculate_combined_commute(
                                effective_main,
                                effective_sub,
                                km,
                                int(work_days_val),
                                extra_destinations=spec["extraDestinations"],
                                consts=consts,
                            )
                            spec["originAddress"] = origin_addr
                            spec["destAddress"] = dest_addr
                            spec["mainTransport"] = sel_main
                            spec["mainTransportCustom"] = custom_main
                            spec["subTransport"] = sel_sub
                            spec["subTransportCustom"] = custom_sub
                            spec["oneWayKm"] = km
                            spec["workDaysPerMonth"] = int(work_days_val)
                            spec["monthlyCommuteCost"] = int(est_cost)
                            spec["calcNote"] = f"[OSRM 路網] 單程 {km}km｜{est_note}"
                            st.session_state[f"_pending_km_{pid}"] = km
                            st.session_state[f"_pending_cost_{pid}"] = int(est_cost)
                            save_data(data)
                            st.success(f"試算完成！{spec['calcNote']}")
                            st.rerun()
                        else:
                            st.warning(osrm_err or "OSRM 路線查詢失敗，請確認地址或手動輸入公里數。")

                if spec.get("calcNote"):
                    st.caption(f"📌 試算說明：{spec['calcNote']}")

# ------------------------------------------
# TAB 3: 多物件總成本比較與匯出
# ------------------------------------------
with tab3:
    if not data["properties"]:
        st.warning("目前沒有已儲存的房屋物件，請先至第一分頁新增。")
    else:
        st.subheader("📅 步驟 1：選擇試算租期區間與比較物件")
        ctrl1, ctrl2, ctrl3 = st.columns([1, 1.3, 2])

        with ctrl1:
            start_month = st.selectbox("起租月份", options=list(range(1, 13)), index=5, format_func=lambda m: f"{m} 月起租")

        with ctrl2:
            period_preset = st.selectbox(
                "查看多久的成本？",
                options=["一整年 (12個月)", "夏季高峰 (4個月)", "半年短租 (6個月)", "兩年長約 (24個月)", "自訂月數"],
                index=0,
            )
            if period_preset == "一整年 (12個月)":
                duration_months = 12
            elif period_preset == "夏季高峰 (4個月)":
                duration_months = 4
            elif period_preset == "半年短租 (6個月)":
                duration_months = 6
            elif period_preset == "兩年長約 (24個月)":
                duration_months = 24
            else:
                duration_months = st.number_input("輸入自訂月數", min_value=1, max_value=60, value=12)

        end_month = ((start_month - 1 + duration_months - 1) % 12) + 1
        period_label = f"{start_month}月起算 共{duration_months}個月 (至{end_month}月)"

        with ctrl3:
            all_names = [p["name"] for p in data["properties"]]
            selected_names = st.multiselect("選擇要比較的房屋", options=all_names, default=all_names)

        selected_props = [p for p in data["properties"] if p["name"] in selected_names]

        if not selected_props:
            st.info("請至少勾選一間房屋進行試算。")
        else:
            results = [calculate_property_costs(p, data["habits"], start_month, duration_months, consts=consts) for p in selected_props]

            cheapest = min(results, key=lambda x: x["grand_total"])
            highest_implicit = max(results, key=lambda x: x["implicit_ratio"])

            m1, m2, m3 = st.columns(3)
            m1.metric("🏆 區間總花費最低", cheapest["name"][:14], f"總計 ${cheapest['grand_total']:,} (月均 ${cheapest['monthly_avg']:,})")
            m2.metric("⚠️ 隱性成本佔比最高", highest_implicit["name"][:14], f"佔比 {highest_implicit['implicit_ratio']}% (${highest_implicit['total_implicit']:,})")
            m3.metric("📆 試算時間區間", f"{duration_months} 個月", f"{start_month}月 ~ {end_month}月")

            st.divider()
            st.subheader("📊 步驟 2：顯性 vs. 隱性成本結構（實際金額堆疊橫條圖＋內部佔比標籤）")
            st.caption("橫軸為「實際累積總金額（元）」，長條越長代表總花費越高；每個色塊內部同時顯示該項目的「金額」與「佔該屋總支出百分比」。")

            categories = [
                ("total_rent", "純租金", "#1E3A5F"),
                ("total_mgmt_water_net", "管理費/水費/網路費", "#3B6998"),
                ("total_parking", "車位費", "#5C8D89"),
                ("total_elec", "預估電費", "#E07A5F"),
                ("total_commute", "通勤費", "#F2CC8F"),
            ]

            fig = go.Figure()
            y_labels = [r["name"] for r in results]
            max_grand = max(r["grand_total"] for r in results) if results else 1

            for key, label, color in categories:
                amount_values = []
                text_labels = []
                hover_texts = []
                for r in results:
                    val = r[key]
                    gt = r["grand_total"]
                    pct = (val / gt * 100) if gt > 0 else 0
                    amount_values.append(val)
                    width_ratio = (val / max_grand * 100) if max_grand > 0 else 0
                    if width_ratio >= 8:
                        text_labels.append(f"${val:,}<br>({pct:.1f}%)")
                    elif val > 0:
                        text_labels.append(f"${val:,} ({pct:.0f}%)")
                    else:
                        text_labels.append("")
                    hover_texts.append(f"{r['name']}<br>{label}：${val:,}（佔總支出 {pct:.1f}%）")

                fig.add_trace(
                    go.Bar(
                        name=label,
                        y=y_labels,
                        x=amount_values,
                        orientation="h",
                        marker=dict(color=color, line=dict(color="white", width=1.5)),
                        text=text_labels,
                        textposition="inside",
                        insidetextanchor="middle",
                        textfont=dict(size=12, color="#1F2937" if color == "#F2CC8F" else "white"),
                        hovertext=hover_texts,
                        hoverinfo="text",
                    )
                )

            fig.add_trace(
                go.Scatter(
                    y=y_labels,
                    x=[r["grand_total"] for r in results],
                    mode="text",
                    text=[f"  總計 ${r['grand_total']:,}" for r in results],
                    textposition="middle right",
                    textfont=dict(size=13, color="#111827", family="Arial Black"),
                    showlegend=False,
                    hoverinfo="skip",
                )
            )

            fig.update_layout(
                barmode="stack",
                xaxis=dict(
                    title=f"區間累積總花費 (新台幣 元)｜{period_label}",
                    tickformat=",",
                    range=[0, max_grand * 1.18],
                ),
                yaxis=dict(autorange="reversed"),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
                height=max(280, len(results) * 100 + 100),
                margin=dict(l=10, r=40, t=50, b=40),
            )
            st.plotly_chart(fig, use_container_width=True)

            st.subheader("📋 步驟 3：詳細成本比較表與報表匯出")
            summary_rows = []
            for r in results:
                prop_meta = next((item for item in selected_props if item["id"] == r["id"]), {})
                tags_str = "、".join(prop_meta.get("lifeTags", [])) or "-"
                url_str = prop_meta.get("listingUrl", "").strip() or "-"
                summary_rows.append(
                    {
                        "房屋名稱": r["name"],
                        "周圍生活圈": tags_str,
                        "租屋網連結": url_str,
                        "純租金總計": f"${r['total_rent']:,}",
                        "管理與固定雜費": f"${r['total_mgmt_fixed']:,}",
                        "顯性成本小計": f"${r['total_explicit']:,}",
                        "預估電費總計": f"${r['total_elec']:,}",
                        "網路與通勤總計": f"${r['total_net_commute']:,}",
                        "隱性成本小計": f"${r['total_implicit']:,}",
                        "區間總花費": f"${r['grand_total']:,}",
                        "真實月均支出": f"${r['monthly_avg']:,}",
                        "隱性佔比": f"{r['implicit_ratio']}%",
                        "首月入住現金(含押金)": f"${r['upfront_cash']:,}",
                    }
                )
            df_summary = pd.DataFrame(summary_rows)
            st.dataframe(df_summary, use_container_width=True, hide_index=True)

            exp1, exp2, _ = st.columns([1, 1, 2])
            with exp1:
                csv_bytes = df_summary.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    label="📥 匯出比較表 (CSV / Excel可開)",
                    data=csv_bytes,
                    file_name=f"租屋成本比較_{duration_months}個月_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    use_container_width=True,
                )
            with exp2:
                pdf_bytes = generate_comparison_pdf(df_summary, period_label, data["habits"])
                st.download_button(
                    label="📄 匯出比較報表 (PDF)",
                    data=pdf_bytes,
                    file_name=f"租屋成本比較_{duration_months}個月_{datetime.now().strftime('%Y%m%d')}.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )

            with st.expander("🔍 查看各房屋「逐月」夏/非夏花費明細"):
                for r in results:
                    st.markdown(f"**🏠 {r['name']}**（真實月均：${r['monthly_avg']:,}）")
                    st.dataframe(pd.DataFrame(r["monthly_records"]), use_container_width=True, hide_index=True)
