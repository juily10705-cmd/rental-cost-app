# ==========================================
# rental_parser.py - 文字正規化與租屋全文解析
# ==========================================
import re
from rental_config import LIFE_TAG_OPTIONS


def normalize_text(text: str) -> str:
    res = []
    for char in text:
        code = ord(char)
        if code == 0x3000:
            code = 0x0020
        elif 0xFF01 <= code <= 0xFF5E:
            code -= 0xFEE0
        res.append(chr(code))
    cleaned = "".join(res)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def parse_rental_text(raw_text: str) -> dict:
    text = normalize_text(raw_text)
    status = {}

    first_line = raw_text.strip().splitlines()[0] if raw_text.strip() else "未命名租屋物件"
    name = first_line[:28].strip()

    # 1. 地址自動萃取
    address = ""
    status["address"] = "MISSING"
    m_addr_label = re.search(r"(?:地址|地點|位置)[：:\s]*([^\n,，。;；]{5,45})", raw_text)
    if m_addr_label:
        address = m_addr_label.group(1).strip()
        status["address"] = "CONFIRMED"
    else:
        m_tw_addr = re.search(
            r"((?:台北|臺北|新北|桃園|台中|臺中|台南|臺南|高雄|基隆|新竹|苗栗|彰化|南投|雲林|嘉義|屏東|宜蘭|花蓮|台東|臺東)[市縣][^\s,，。;；]{2,35}(?:路|街|道|巷|弄|號|段)[^\s,，。;；]{0,15})",
            text,
        )
        if m_tw_addr:
            address = m_tw_addr.group(1).strip()
            status["address"] = "CONFIRMED"

    # 2. 月租金
    rent = 0
    status["monthlyRent"] = "MISSING"
    rent_patterns = [
        r"(?:租金|月租)[：:\s]*(\d{1,3}(?:,\d{3})*|\d+)\s*元?",
        r"(\d{1,3}(?:,\d{3})*|\d+)\s*元\s*/\s*月",
        r"\$\s*(\d{1,3}(?:,\d{3})*|\d+)",
    ]
    for pat in rent_patterns:
        matches = re.findall(pat, text)
        for m in matches:
            val = int(m.replace(",", ""))
            if 2500 <= val <= 200000:
                rent = val
                status["monthlyRent"] = "CONFIRMED"
                break
        if rent > 0:
            break

    # 3. 管理費
    mgmt = 0
    status["managementFee"] = "MISSING"
    if re.search(r"(?:含管理費|免管理費|無管理費|管理費[：:\s]*0)", text):
        mgmt = 0
        status["managementFee"] = "CONFIRMED"
    else:
        m_mgmt = re.search(r"管理費[：:\s]*(\d{1,3}(?:,\d{3})*|\d+)", text)
        if m_mgmt:
            mgmt = int(m_mgmt.group(1).replace(",", ""))
            status["managementFee"] = "CONFIRMED"

    # 4. 偵測「包水電 / 水電全包 / 含水電網路」
    bundle_water_elec = bool(re.search(r"(?:包水電|水電全包|含水電|水電費全包|租金含水電)", text))
    bundle_all = bool(re.search(r"(?:水電網路全包|全包式|包水電網路|含水電網路)", text))

    # 5. 水費與包水判斷
    water = 0
    has_water = False
    status["waterFee"] = "MISSING"
    if bundle_water_elec or bundle_all or re.search(r"(?:包水|含水|免水費|台水)", text):
        water = 0
        has_water = True
        status["waterFee"] = "CONFIRMED"
    else:
        m_water = re.search(r"水費[：:\s]*(\d{1,3}(?:,\d{3})*|\d+)", text)
        if m_water:
            water = int(m_water.group(1).replace(",", ""))
            has_water = water == 0
            status["waterFee"] = "CONFIRMED"

    # 6. 網路判斷
    has_internet = False
    if bundle_all or re.search(r"(?:含網路|包網路|附網路|免費\s*wi-?fi|免費網路)", text, re.IGNORECASE):
        if not re.search(r"(?:不含網路|無網路|無附網路)", text):
            has_internet = True

    # 7. 車位費
    parking = 0
    m_park = re.search(r"(?:車位|停車費)[：:\s]*(\d{1,3}(?:,\d{3})*|\d+)", text)
    if m_park:
        parking = int(m_park.group(1).replace(",", ""))

    # 8. 電費規則與公共電費分攤
    elec_type = "FIXED_FLAT"
    summer_rate = 5.0
    non_summer_rate = 5.0
    has_electricity = False
    status["electricity"] = "MISSING"

    shared_fee = 0
    m_shared = re.search(r"(?:公共電費|公電|梯間電費)[：:\s]*(\d{1,3}(?:,\d{3})*|\d+)\s*元?", text)
    if m_shared:
        shared_fee = int(m_shared.group(1).replace(",", ""))

    m_ac_only = re.search(r"(?:冷氣另計|冷氣電費另計|僅冷氣).*?(\d+(?:\.\d+)?)\s*元?", text)
    if not m_ac_only and re.search(r"(?:冷氣另計|冷氣電費另計)", text):
        m_ac_rate = re.search(r"(?:一度|每度|電費)[：:\s]*(\d+(?:\.\d+)?)\s*元?", text)
        rate = float(m_ac_rate.group(1)) if m_ac_rate else 5.0
        elec_type = "AC_ONLY"
        summer_rate = rate
        non_summer_rate = rate
        status["electricity"] = "CONFIRMED"
    elif m_ac_only:
        rate = float(m_ac_only.group(1))
        elec_type = "AC_ONLY"
        summer_rate = rate if 1.0 <= rate <= 15.0 else 5.0
        non_summer_rate = summer_rate
        status["electricity"] = "CONFIRMED"
    elif bundle_water_elec or bundle_all or re.search(r"(?:包電|含電費|免電費|租金含電)", text):
        elec_type = "INCLUDED"
        summer_rate = 0.0
        non_summer_rate = 0.0
        has_electricity = True
        status["electricity"] = "CONFIRMED"
    elif re.search(r"(?:台電|依電力公司|帳單計費)", text):
        elec_type = "TAIPOWER"
        summer_rate = 0.0
        non_summer_rate = 0.0
        status["electricity"] = "CONFIRMED"
    else:
        m_summer = re.search(r"夏[季月][：:\s]*(\d+(?:\.\d+)?)\s*元?", text)
        m_nonsummer = re.search(r"(?:非夏[季月]|冬[季月])[：:\s]*(\d+(?:\.\d+)?)\s*元?", text)
        if m_summer and m_nonsummer:
            elec_type = "FIXED_SEASONAL"
            summer_rate = float(m_summer.group(1))
            non_summer_rate = float(m_nonsummer.group(1))
            status["electricity"] = "CONFIRMED"
        else:
            m_flat = re.search(r"(?:一度|每度|電費)[：:\s]*(\d+(?:\.\d+)?)\s*元?", text)
            if m_flat:
                rate = float(m_flat.group(1))
                if 1.0 <= rate <= 15.0:
                    elec_type = "FIXED_FLAT"
                    summer_rate = rate
                    non_summer_rate = rate
                    status["electricity"] = "CONFIRMED"

    # 9. 押金月數
    deposit_months = 2
    if re.search(r"押金[：:\s]*(?:二|2)個月", text):
        deposit_months = 2
    elif re.search(r"押金[：:\s]*(?:一|1)個月", text):
        deposit_months = 1

    # 10. 是否頂加
    is_top = bool(re.search(r"(?:頂加|頂樓加蓋)", text))

    # 11. 租屋網連結自動萃取
    m_url = re.search(r"(https?://[^\s一-鿿]+)", raw_text)
    listing_url = m_url.group(1).strip() if m_url else ""

    # 12. 周圍生活圈標籤自動偵測
    tag_keywords = {
        "近捷運": r"(?:近捷運|捷運站|走路\d+分到捷運)",
        "近公車站": r"(?:公車站|站牌)",
        "便利商店/超商": r"(?:7-11|全家|萊爾富|OK超商|超商|便利商店)",
        "全聯/超市": r"(?:全聯|家樂福|美廉社|頂好|超市|大潤發|好市多)",
        "傳統市場/夜市": r"(?:傳統市場|黃昏市場|早市|夜市)",
        "公園綠地": r"(?:公園|綠地|河濱)",
        "學區/校園": r"(?:學校|國小|國中|高中|大學|學區)",
        "醫院/診所": r"(?:醫院|診所|藥局)",
        "商圈/百貨": r"(?:商圈|百貨|誠品|購物中心)",
        "健身房/運動中心": r"(?:健身房|運動中心|World Gym|健身工廠)",
        "垃圾代收": r"(?:垃圾代收|代收垃圾|子母車)",
        "可開伙": r"(?:可開伙|可炊|流理台)",
        "可養寵物": r"(?:可寵|可養寵)",
    }
    detected_tags = [
        tag_label
        for tag_label, pat in tag_keywords.items()
        if tag_label in LIFE_TAG_OPTIONS and re.search(pat, text, re.IGNORECASE)
    ]

    return {
        "name": name,
        "address": address,
        "listingUrl": listing_url,
        "lifeTags": detected_tags,
        "sourceText": raw_text,
        "explicitCosts": {
            "monthlyRent": rent,
            "managementFee": mgmt,
            "waterFee": water,
            "internetFee": 0,
            "parkingFee": parking,
        },
        "includedAmenities": {
            "hasInternet": has_internet,
            "hasWater": has_water,
            "hasElectricity": has_electricity,
            "isTopFloorAdd": is_top,
        },
        "electricityRule": {
            "type": elec_type,
            "summerRate": summer_rate,
            "nonSummerRate": non_summer_rate,
            "acOnlyRatio": 0.65,
            "sharedMonthlyFee": shared_fee,
        },
        "depositMonths": deposit_months,
        "agentFee": 0,
        "_parseStatus": status,
    }
